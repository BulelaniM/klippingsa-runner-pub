"""Development-only rights-aware image reuse; shared identity, separate styling."""
import json
import pathlib
import sqlite3
from contextlib import contextmanager
from PIL import Image
from newsroom.common import file_sha,scoped,utc
from rights_guardian import require_permitted

class AssetVault:
    def __init__(self,root,*,max_records=1000,max_asset_bytes=10_000_000):
        self.root=pathlib.Path(root).resolve()
        from newsroom.common import guard_write
        self.max_records=max(0,int(max_records));self.max_asset_bytes=max(0,int(max_asset_bytes))
        self.path=guard_write(self.root/'work/research/research.sqlite3');self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as c:c.executescript('''CREATE TABLE IF NOT EXISTS extension_vault(asset_id TEXT PRIMARY KEY,entity_id TEXT,metadata TEXT,revoked INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS extension_aliases(alias TEXT,entity_id TEXT,PRIMARY KEY(alias,entity_id));
        CREATE TABLE IF NOT EXISTS extension_asset_uses(asset_id TEXT,context TEXT,channel TEXT,at TEXT);''')
    @contextmanager
    def connect(self):
        c=sqlite3.connect(self.path)
        try:
            with c:yield c
        finally:c.close()
    def register(self,asset,aliases=()):
        if asset.get('identity_verified') is not True or not asset.get('canonical_entity_id'):raise ValueError('STABLE_VERIFIED_IDENTITY_REQUIRED')
        require_permitted(asset,asset.get('context'))
        original=scoped(self.root,asset['original_path']);derivative=scoped(self.root,asset['derivative_path'])
        if original.stat().st_size>self.max_asset_bytes or derivative.stat().st_size>self.max_asset_bytes:raise ValueError('VAULT_ASSET_SIZE_CAP')
        if file_sha(original)!=asset['sha256'] or file_sha(derivative)!=asset['derivative_sha256']:raise ValueError('ASSET_INTEGRITY_FAILURE')
        with Image.open(derivative) as image:
            if list(image.size)!=asset.get('dimensions'):raise ValueError('ASSET_DIMENSION_MISMATCH')
        with self.connect() as c:
            old=c.execute('SELECT metadata FROM extension_vault WHERE asset_id=?',(asset['asset_id'],)).fetchone()
            if old is None and c.execute('SELECT COUNT(*) FROM extension_vault').fetchone()[0]>=self.max_records:raise ValueError('VAULT_RECORD_QUOTA')
            payload=json.dumps(asset,sort_keys=True)
            if old and old[0]!=payload:raise ValueError('ASSET_ID_IMMUTABLE_CREATE_NEW_VERSION')
            c.execute('INSERT OR IGNORE INTO extension_vault VALUES(?,?,?,0)',(asset['asset_id'],asset['canonical_entity_id'],payload))
            c.executemany('INSERT OR IGNORE INTO extension_aliases VALUES(?,?)',[(a.casefold(),asset['canonical_entity_id']) for a in aliases])
    def resolve_alias(self,name):
        with self.connect() as c:rows=c.execute('SELECT entity_id FROM extension_aliases WHERE alias=?',(name.casefold(),)).fetchall()
        return rows[0][0] if len(rows)==1 else None
    def get(self,entity_id,context,channel):
        with self.connect() as c:rows=c.execute('SELECT metadata FROM extension_vault WHERE entity_id=? AND revoked=0',(entity_id,)).fetchall()
        for row in rows:
            asset=json.loads(row[0])
            try:
                require_permitted(asset,context)
                if file_sha(scoped(self.root,asset['derivative_path']))!=asset['derivative_sha256']:continue
            except (ValueError,OSError):continue
            with self.connect() as c:c.execute('INSERT INTO extension_asset_uses VALUES(?,?,?,?)',(asset['asset_id'],context,channel,utc()))
            return asset
        return None
    def revoke(self,asset_id):
        with self.connect() as c:c.execute('UPDATE extension_vault SET revoked=1 WHERE asset_id=?',(asset_id,))

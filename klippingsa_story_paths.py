"""Channel-scoped external storage; DEV contains code, never new media or caches."""
from pathlib import Path
import os
import shutil
import uuid

DEV_ROOT=Path('C:/Users/Bulel/sa_viral_bot_dev_planv2_gate_20261014_172223')
PROD_ROOT=Path('C:/Users/Bulel/sa_viral_bot')
DATA_ROOT=Path('D:/SA_Viral_Bot/KlippingSA/story_first_refresh_20261117')
DIRECTORIES=('downloads','audio','cache','temp','renders','assets','research','reports')


def within(path,parent):
    return Path(path).resolve().is_relative_to(Path(parent).resolve())


class Storage:
    def __init__(self,root=DEV_ROOT,data_root=None):
        self.root=Path(root).resolve()
        if within(self.root,PROD_ROOT):
            raise PermissionError('Production storage is prohibited')
        self.is_dev=self.root==DEV_ROOT.resolve()
        if not self.is_dev and (self.root.drive.upper()!='D:' or not within(self.root,DATA_ROOT/'temp')):
            raise ValueError('Non-DEV roots are restricted to confined external test fixtures')
        candidate=Path(data_root).resolve() if data_root is not None else (DATA_ROOT.resolve() if self.is_dev else self.root)
        # Generic gate/test callers retain their confined root; only real DEV
        # can access the explicitly named channel data namespace on D:.
        if self.is_dev:
            if candidate.drive.upper()!='D:' or not within(candidate,DATA_ROOT):
                raise ValueError('Channel data must remain inside its explicit external namespace')
        elif not within(candidate,self.root):
            raise ValueError('Fixture data cannot escape its supplied root')
        self.data_root=candidate

    def input(self,value,*,allow_code_refs=False):
        candidate=Path(value)
        if not candidate.is_absolute():
            code=self.root/candidate
            candidate=code if allow_code_refs and code.exists() else self.data_root/candidate
        candidate=candidate.resolve()
        if within(candidate,PROD_ROOT):
            raise PermissionError('Production access is prohibited')
        if within(candidate,self.data_root) or (allow_code_refs and within(candidate,self.root)):
            return candidate
        raise ValueError('Path escapes channel external storage or approved code references')

    def output(self,value):
        return self.input(value,allow_code_refs=False)

    @property
    def temp_dir(self):
        return self.output('temp')

    def ensure(self):
        if self.is_dev and not Path('D:/').is_dir():
            raise RuntimeError('External drive D is unavailable; no fallback')
        anchor=Path(self.data_root.anchor) if self.is_dev else self.root
        if shutil.disk_usage(anchor).free<2_000_000_000:
            raise RuntimeError('External storage has insufficient free space')
        for name in DIRECTORIES:
            self.output(name).mkdir(parents=True,exist_ok=True)
        probe=self.temp_dir/('write-probe-'+uuid.uuid4().hex)
        with probe.open('x',encoding='utf-8') as f:
            f.write('channel storage probe')
        probe.unlink()  # Only the unique probe created above.
        return self

    def configure_environment(self):
        self.ensure()
        for name in ('TEMP','TMP','TMPDIR'):
            os.environ[name]=str(self.temp_dir)
        for name in ('HF_HOME','HUGGINGFACE_HUB_CACHE','TORCH_HOME','XDG_CACHE_HOME',
                     'NUMBA_CACHE_DIR','CUDA_CACHE_PATH','MPLCONFIGDIR'):
            os.environ[name]=str(self.output('cache')/name.lower())
        font_cache=self.output('cache/fontconfig');font_cache.mkdir(parents=True,exist_ok=True)
        font_config=self.output('cache/fonts.conf')
        from xml.sax.saxutils import escape
        font_config.write_text('<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "fonts.dtd"><fontconfig>'
            '<dir>C:/Windows/Fonts</dir><cachedir>'+escape(str(font_cache).replace('\\','/'))+
            '</cachedir></fontconfig>',encoding='utf-8')
        os.environ['FONTCONFIG_FILE']=str(font_config)
        os.environ['FONTCONFIG_PATH']=str(font_config.parent)
        os.environ['FC_CACHEDIR']=str(font_cache)
        os.environ['PYTHONDONTWRITEBYTECODE']='1'
        return self


def resolve_allowed(root,value,*,allow_code_refs=True):
    """Compatibility boundary for read-only references and source-bound gate data."""
    # Render/validation helpers receive the real data namespace, whereas test
    # fixtures receive their own confined temp root. Keep those cases distinct.
    if Path(root).resolve()==DATA_ROOT.resolve():
        return Storage(DEV_ROOT).input(value,allow_code_refs=allow_code_refs)
    return Storage(root).input(value,allow_code_refs=allow_code_refs)

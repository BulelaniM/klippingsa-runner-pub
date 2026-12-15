"""Strict temporary-workspace path policy for the isolated Modal worker only."""
from pathlib import Path

REMOTE_SANDBOX = Path("/mnt/klippingsa_story_first")


class RemoteStorage:
    """Resolve worker inputs/outputs only inside one extracted job workspace."""
    def __init__(self, root=REMOTE_SANDBOX / "workspace", data_root=None, *, sandbox_root=None):
        sandbox = Path(sandbox_root or REMOTE_SANDBOX).resolve()
        candidate = Path(root).resolve()
        if not candidate.is_relative_to(sandbox) or candidate == sandbox:
            raise ValueError("REMOTE_WORKSPACE_OUTSIDE_SANDBOX")
        data = Path(data_root).resolve() if data_root is not None else candidate
        if data != candidate:
            raise ValueError("REMOTE_DATA_ROOT_MUST_EQUAL_WORKSPACE")
        self.root = candidate
        self.data_root = data
        self.is_dev = False

    def input(self, value, *, allow_code_refs=False):
        candidate = Path(value)
        if not candidate.is_absolute():
            candidate = self.root / candidate
        resolved = candidate.resolve(strict=False)
        if not resolved.is_relative_to(self.root):
            raise ValueError("REMOTE_PATH_OUTSIDE_WORKSPACE")
        current = self.root
        for part in resolved.relative_to(self.root).parts:
            current = current / part
            if current.is_symlink():
                raise ValueError("REMOTE_SYMLINK_REJECTED")
        return resolved

    def output(self, value):
        return self.input(value)

    def ensure(self):
        self.root.mkdir(parents=True, exist_ok=True)
        return self

    def configure_environment(self):
        return self.ensure()

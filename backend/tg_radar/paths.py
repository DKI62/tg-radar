"""Portable storage is anchored to the installed application, independent of cwd."""
from pathlib import Path
import os
import sys
from tempfile import TemporaryFile


def portable_data_directory() -> Path:
    root = (Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False)
            else Path(__file__).resolve().parents[2])
    return root / 'data'


def prepare_data_directory(directory: Path) -> Path:
    directory = directory.absolute()
    secrets = directory / 'secrets'
    protected_paths = (directory, secrets, *(secrets / name for name in
                        ('telegram.bin', 'telegram.tmp', 'ai-providers.bin', 'ai-providers.tmp')))
    if any(path.is_symlink() or path.is_junction() for path in protected_paths):
        raise OSError('Data directory and vault must use physical paths')
    if os.name == 'nt':
        _restrict_windows_access(protected_paths)
    else:
        directory.mkdir(parents=True, exist_ok=True)
    # Probe an actual write before launching the GUI or opening SQLite.
    with TemporaryFile(dir=directory):
        pass
    return directory


def _restrict_windows_access(paths: tuple[Path, ...]) -> None:
    import clr  # noqa: F401  (pythonnet is already required by Windows WebView2)
    from System.IO import Directory, File
    from System.Security.AccessControl import (
        AccessControlType, DirectorySecurity, FileSecurity, FileSystemAccessRule,
        FileSystemRights, InheritanceFlags, PropagationFlags,
    )
    from System.Security.Principal import SecurityIdentifier, WindowsIdentity

    with_identity = WindowsIdentity.GetCurrent()
    try:
        user = with_identity.User
        system = SecurityIdentifier('S-1-5-18')
        for path in paths:
            is_directory = path in paths[:2]
            if path != paths[0] and not path.exists():
                continue
            security = DirectorySecurity() if is_directory else FileSecurity()
            security.SetOwner(user)
            security.SetAccessRuleProtection(True, False)
            for sid in (user, system):
                rule = (FileSystemAccessRule(sid, FileSystemRights.FullControl,
                                             InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit,
                                             getattr(PropagationFlags, 'None'), AccessControlType.Allow)
                        if is_directory else FileSystemAccessRule(sid, FileSystemRights.FullControl,
                                                                  AccessControlType.Allow))
                security.AddAccessRule(rule)
            access = Directory if is_directory else File
            if is_directory and not path.exists():
                Directory.CreateDirectory(str(path), security)
            access.SetAccessControl(str(path), security)
            actual = access.GetAccessControl(str(path))
            rules = list(actual.GetAccessRules(True, True, SecurityIdentifier))
            identities = {rule.IdentityReference.Value for rule in rules
                          if rule.AccessControlType == AccessControlType.Allow
                          and rule.FileSystemRights == FileSystemRights.FullControl}
            if (actual.GetOwner(SecurityIdentifier).Value != user.Value or len(rules) != 2
                    or identities != {user.Value, system.Value} or not actual.AreAccessRulesProtected):
                raise OSError('Could not verify private storage permissions')
    finally:
        with_identity.Dispose()

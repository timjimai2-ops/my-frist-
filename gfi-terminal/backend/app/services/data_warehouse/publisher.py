"""Separate offline publisher. Deployment policy belongs to the read-only installation."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile
from uuid import uuid4

from . import recovery
from .maintenance import checked_path, require_ready
from .duckdb_manager import RESEARCH_ROOT

# No live identity or production target is provisioned in the development checkout.
RELEASE_ROOT = None
PUBLISHER_SID = None

ACL_CHECK = r"""
$ErrorActionPreference = 'Stop'
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
if ($sid -ne $env:GFI_EXPECTED_SID) { throw 'Wrong publisher' }
$root = Get-Item -LiteralPath $env:GFI_RELEASE_ROOT
if ((Get-Volume -DriveLetter $root.PSDrive.Name).FileSystem -ne 'NTFS') { throw 'NTFS required' }
$allowed = @($sid, 'S-1-5-18', 'S-1-5-32-544')
foreach ($node in @($root.Parent,$root) + @(Get-ChildItem -LiteralPath $root.FullName -Force)) {
    if ($node.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Reparse point' }
    $acl = Get-Acl -LiteralPath $node.FullName
    if ($allowed -notcontains $acl.GetOwner([Security.Principal.SecurityIdentifier]).Value) { throw 'Owner' }
    foreach ($rule in $acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])) {
        if ($rule.AccessControlType -ne 'Allow' -or $allowed -contains $rule.IdentityReference.Value) { continue }
        $read = [int][Security.AccessControl.FileSystemRights]::ReadAndExecute -bor 1048576
        if ([int]$rule.FileSystemRights -band (-bnot $read)) { throw 'Excessive access' }
    }
}
"""


def check_identity(directory):
    if directory.is_relative_to(RESEARCH_ROOT):
        raise PermissionError("Research directories cannot publish")
    if not RELEASE_ROOT or not PUBLISHER_SID or directory != checked_path(RELEASE_ROOT):
        raise PermissionError("No protected release root or publisher identity")
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    env = {"SystemRoot": os.environ["SystemRoot"], "GFI_EXPECTED_SID": PUBLISHER_SID,
           "GFI_RELEASE_ROOT": str(directory)}
    subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command", ACL_CHECK],
                   env=env, check=True, timeout=30)


def check_scope(directory):
    if directory.is_relative_to(RESEARCH_ROOT):
        raise PermissionError("Research directories cannot publish")
    # Standalone temporary test warehouses have no deployment authority.
    if RELEASE_ROOT and directory == checked_path(RELEASE_ROOT):
        check_identity(directory)
    elif not directory.is_relative_to(checked_path(tempfile.gettempdir())):
        raise PermissionError("Unprovisioned publication directory")


def release(target, candidate, manifest):
    target = checked_path(target)
    if checked_path(candidate).is_relative_to(RESEARCH_ROOT):
        raise PermissionError("Research snapshots cannot be published")
    directory = target.parent
    check_identity(directory)
    if require_ready(directory)["target"] != target.name:
        raise PermissionError("Unregistered release")
    # Copy into the publisher's own ACL boundary, never move a business-owned inode.
    work = directory / (uuid4().hex + ".duckdb")
    recovery._copy(checked_path(candidate), work)
    backup = recovery.backup_database(target, directory)
    check_identity(directory)
    recovery.replace_verified(target, work, backup, manifest)
    require_ready(directory)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("target", "candidate", "manifest"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    release(args.target, args.candidate, args.manifest)

import pytest

from fmradio.places import address


@pytest.mark.parametrize(
    "chosen, remembered",
    [
        ("/run/user/1000/kio-fuse-ncBrjG/smb/nas/music/FM Radio", "smb://nas/music/FM%20Radio"),
        ("/run/user/1000/kio-fuse-ncBrjG/smb/me@nas/a/100% #1", "smb://me@nas/a/100%25%20%231"),
        ("/run/user/1000/kio-fuse-ncBrjG/sftp/nas:2222/srv", "sftp://nas:2222/srv"),
        ("smb://nas/music", "smb://nas/music"),
        ("smb://nas/FM Radio", "smb://nas/FM%20Radio"),
        (" smb://me:secret@nas/music ", "smb://me@nas/music"),  # KDE asks for the password itself
        ("file:///home/me/FM%20Radio", "/home/me/FM Radio"),
        ("/mnt/nas/music/", "/mnt/nas/music"),
        ("music", ""), ("smb://", ""), ("", ""),
    ],
)
def test_address(chosen, remembered):
    assert address(chosen) == remembered

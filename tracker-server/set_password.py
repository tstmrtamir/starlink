"""Create or replace the dashboard password hash in a private file."""
import getpass
import hashlib
import os
from pathlib import Path

password = getpass.getpass('New dashboard password (at least 12 characters): ')
confirm = getpass.getpass('Repeat password: ')
if password != confirm or len(password) < 12:
    raise SystemExit('Passwords must match and contain at least 12 characters.')
salt = os.urandom(16)
digest = hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1)
path = Path(__file__).with_name('password.hash')
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, 'w', encoding='ascii') as f:
    f.write(f'{salt.hex()}:{digest.hex()}\n')
os.chmod(path, 0o600)
print('Dashboard password saved.')

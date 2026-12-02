"""Tao bcrypt hash cho ADMIN_PASSWORD_HASH.  Chay: python hash_password.py"""
import getpass

import bcrypt

if __name__ == "__main__":
    pw = getpass.getpass("Mat khau moi: ")
    if len(pw) < 10:
        raise SystemExit("Mat khau nen dai it nhat 10 ky tu.")
    if pw != getpass.getpass("Nhap lai: "):
        raise SystemExit("Hai lan nhap khong khop.")
    print(bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode())

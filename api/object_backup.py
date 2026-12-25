import argparse
from uuid import UUID
from zipfile import ZIP_DEFLATED, ZipFile

from botocore.exceptions import ClientError

from . import store


def valid_key(key):
    try:
        return str(UUID(key)) == key
    except ValueError:
        return False


def keys():
    if store.s3:
        pages = store.s3.get_paginator("list_objects_v2").paginate(Bucket=store.bucket)
        return (entry["Key"] for page in pages for entry in page.get("Contents", []) if valid_key(entry["Key"]))
    return (path.name for path in store.DATA.iterdir() if path.is_file() and valid_key(path.name))


def snapshot(path):
    with ZipFile(path, "x", compression=ZIP_DEFLATED) as archive:
        for key in sorted(keys()):
            archive.writestr(key, store.read_object(key))


def restore(path, verify=False):
    with ZipFile(path) as archive:
        names = archive.namelist()
        if any(not valid_key(name) for name in names) or len(names) != len(set(names)):
            raise ValueError("The archive contains unexpected object keys.")
        for name in names:
            expected = archive.read(name)
            try:
                existing = store.read_object(name)
            except FileNotFoundError:
                existing = None
            except ClientError as error:
                if error.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
                    raise
                existing = None
            if existing is not None:
                if existing != expected:
                    raise ValueError(f"Object {name} already exists with different content.")
            elif verify:
                raise ValueError(f"Object {name} was not restored.")
            else:
                store.write_object(name, expected)
    print(f"{'Verified' if verify else 'Restored'} {len(names)} objects")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["snapshot", "restore", "verify"])
    parser.add_argument("archive")
    args = parser.parse_args()
    if args.action == "snapshot":
        snapshot(args.archive)
    else:
        restore(args.archive, verify=args.action == "verify")

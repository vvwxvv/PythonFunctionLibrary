#!/usr/bin/env python3
"""
mongo_exporter.py — core MongoDB export logic, with debug logging.

The connection string (secret, same for every database) comes from
.env (MONGO_URI). database_name and output_folder are always passed
in as function arguments, typed/selected per run — never read from env,
since each database is different.

Each export run creates one timestamped folder inside output_folder:

    <database_name>_mongodb_data_YYYY_MM_DD_HH_MM_SS/
        csv/
            <collection>.csv
        json/
            <collection>.json

Every step prints [debug] lines so a "0 collections" run is easy to
diagnose from the console/log output: connection target, databases
visible to this user, exact database name being queried, and
collection names found.

Public functions:
    list_all_databases()          -> every database visible to this connection
    list_exportable_databases()   -> above, minus admin/local/config (for a dropdown)
    list_collections(db)          -> collection names in one database
    export_database_to_csv_json() -> run the full export, returns a summary dict
"""

import os
import csv
import json
import re
from datetime import datetime, date
from pathlib import Path

from pymongo import MongoClient
from pymongo.errors import PyMongoError
from bson import ObjectId
from bson.json_util import dumps as bson_dumps
from dotenv import load_dotenv

load_dotenv()

MONGO_URI = os.getenv("MONGO_URI")

_SYSTEM_DATABASES = {"admin", "local", "config"}


# --------------------------------------------------------------------------
# Connection helpers
# --------------------------------------------------------------------------

def _mask_uri(uri: str) -> str:
    """Hide the password when printing the URI to logs."""
    if not uri:
        return "(empty)"
    return re.sub(r"://([^:]+):([^@]+)@", r"://\1:****@", uri)


def _validate_env() -> None:
    print(f"[debug] MONGO_URI = {_mask_uri(MONGO_URI)}")
    if not MONGO_URI:
        raise RuntimeError(
            "Missing required env var: MONGO_URI. Check your .env file."
        )


def _get_client() -> MongoClient:
    _validate_env()
    try:
        client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=8000)
        client.admin.command("ping")
        print("[debug] Connected to MongoDB successfully.")
        return client
    except PyMongoError as e:
        print(f"[debug] Connection FAILED: {e}")
        raise RuntimeError(f"Could not connect to MongoDB: {e}") from e


# --------------------------------------------------------------------------
# Small utilities
# --------------------------------------------------------------------------

def _safe_name(name: str) -> str:
    """Make a string filesystem-safe for use in a folder/file name."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", name.strip())


def _json_safe(value):
    """Convert a value to something json.dump() can serialize."""
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_safe(v) for v in value]
    return value


def _flatten_doc(doc: dict, parent_key: str = "", sep: str = ".") -> dict:
    """
    Flatten a document for CSV output. Nested dicts get dot-joined keys;
    lists and any remaining nested structures are serialized as JSON
    strings so no data is silently dropped.
    """
    flat = {}
    for key, value in doc.items():
        new_key = f"{parent_key}{sep}{key}" if parent_key else key
        if isinstance(value, ObjectId):
            flat[new_key] = str(value)
        elif isinstance(value, (datetime, date)):
            flat[new_key] = value.isoformat()
        elif isinstance(value, dict):
            flat.update(_flatten_doc(value, new_key, sep))
        elif isinstance(value, list):
            flat[new_key] = json.dumps(_json_safe(value), ensure_ascii=False)
        else:
            flat[new_key] = value
    return flat


# --------------------------------------------------------------------------
# Discovery (databases / collections)
# --------------------------------------------------------------------------

def list_all_databases() -> list[str]:
    """List every database this connection can see (includes system DBs)."""
    client = _get_client()
    try:
        names = sorted(client.list_database_names())
        print(f"[debug] Databases visible to this connection: {names}")
        return names
    except PyMongoError as e:
        print(f"[debug] Failed to list databases: {e}")
        raise RuntimeError(f"Failed to list databases: {e}") from e
    finally:
        client.close()


def list_exportable_databases() -> list[str]:
    """
    Same as list_all_databases(), minus MongoDB's internal system
    databases (admin, local, config). Use this to populate a dropdown
    so users pick an exact, valid database name — no typos, no case
    mismatches like 'CaoshuApp' vs 'CaoShuApp'.
    """
    all_dbs = list_all_databases()
    exportable = sorted(name for name in all_dbs if name not in _SYSTEM_DATABASES)
    print(f"[debug] Exportable databases (system DBs excluded): {exportable}")
    return exportable


def list_collections(database_name: str) -> list[str]:
    """Return all collection names in the given database."""
    if not database_name:
        raise ValueError("database_name is required.")

    print(f"[debug] Looking up collections for database name: '{database_name}'")

    client = _get_client()
    try:
        all_dbs = sorted(client.list_database_names())
        print(f"[debug] Databases visible to this connection: {all_dbs}")

        if database_name not in all_dbs:
            print(
                f"[debug] WARNING: '{database_name}' is not in the visible "
                f"database list above. Check spelling/case, or your MONGO_URI "
                f"user may not have access to it."
            )

        db = client[database_name]
        names = sorted(db.list_collection_names())
        print(f"[debug] Collections found in '{database_name}': {names}")
        return names
    except PyMongoError as e:
        print(f"[debug] Failed to list collections: {e}")
        raise RuntimeError(f"Failed to list collections: {e}") from e
    finally:
        client.close()


# --------------------------------------------------------------------------
# Export — single collection
# --------------------------------------------------------------------------

def _make_run_folder(database_name: str, output_folder: str) -> Path:
    """
    Create <database_name>_mongodb_data_YYYY_MM_DD_HH_MM_SS/ with csv/
    and json/ subfolders inside output_folder. Returns the run folder path.
    """
    timestamp = datetime.now().strftime("%Y_%m_%d_%H_%M_%S")
    folder_name = f"{_safe_name(database_name)}_mongodb_data_{timestamp}"
    run_folder = Path(output_folder) / folder_name

    (run_folder / "csv").mkdir(parents=True, exist_ok=True)
    (run_folder / "json").mkdir(parents=True, exist_ok=True)

    print(f"[debug] Run folder created: {run_folder}")
    return run_folder


def export_collection_to_json(database_name: str, collection_name: str, json_folder: str) -> str:
    """Export one collection's documents to <collection>.json. Returns the path."""
    client = _get_client()
    try:
        docs = list(client[database_name][collection_name].find())
        print(f"[debug] '{collection_name}': fetched {len(docs)} document(s) for JSON export")
    except PyMongoError as e:
        print(f"[debug] Failed to read collection '{collection_name}': {e}")
        raise RuntimeError(f"Failed to read collection '{collection_name}': {e}") from e
    finally:
        client.close()

    json_path = os.path.join(json_folder, f"{collection_name}.json")
    with open(json_path, "w", encoding="utf-8") as f:
        f.write(bson_dumps(docs, indent=2, ensure_ascii=False))
    print(f"[debug] Wrote {json_path}")

    return json_path


def export_collection_to_csv(database_name: str, collection_name: str, csv_folder: str) -> str:
    """Export one collection's documents to <collection>.csv (flattened). Returns the path."""
    client = _get_client()
    try:
        docs = list(client[database_name][collection_name].find())
        print(f"[debug] '{collection_name}': fetched {len(docs)} document(s) for CSV export")
    except PyMongoError as e:
        print(f"[debug] Failed to read collection '{collection_name}': {e}")
        raise RuntimeError(f"Failed to read collection '{collection_name}': {e}") from e
    finally:
        client.close()

    csv_path = os.path.join(csv_folder, f"{collection_name}.csv")

    if not docs:
        print(f"[debug] '{collection_name}' has 0 documents — writing empty CSV")
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            f.write("")
        return csv_path

    flattened = [_flatten_doc(doc) for doc in docs]

    # union of all keys across documents, in first-seen order, keeps CSV
    # consistent even when collections have inconsistent schemas
    fieldnames = []
    seen = set()
    for row in flattened:
        for key in row.keys():
            if key not in seen:
                seen.add(key)
                fieldnames.append(key)

    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in flattened:
            writer.writerow(row)
    print(f"[debug] Wrote {csv_path} ({len(fieldnames)} column(s))")

    return csv_path


# --------------------------------------------------------------------------
# Export — whole database
# --------------------------------------------------------------------------

def export_database_to_csv_json(database_name: str, output_folder: str) -> dict:
    """
    Export every collection in database_name to both JSON and CSV, inside
    a new timestamped run folder created under output_folder:

        <database_name>_mongodb_data_YYYY_MM_DD_HH_MM_SS/
            csv/<collection>.csv
            json/<collection>.json

    Returns a summary dict:
        {
            "database": database_name,
            "run_folder": str | None,
            "csv_folder": str | None,
            "json_folder": str | None,
            "collections": {
                "<name>": {"json": path, "csv": path, "doc_count": n},
                ...
            }
        }
    If the database has 0 collections (or doesn't exist / isn't
    accessible), no folders are created and "collections" is empty.
    """
    print("[debug] === Starting export ===")
    print(f"[debug] database_name = '{database_name}'")
    print(f"[debug] output_folder = '{output_folder}'")

    if not output_folder:
        raise ValueError("output_folder is required.")
    if not Path(output_folder).is_dir():
        raise ValueError(f"Output folder does not exist: {output_folder}")

    collections = list_collections(database_name)

    if not collections:
        print(
            f"[debug] '{database_name}' has 0 collections OR does not exist "
            f"OR this MONGO_URI user lacks read access to it."
        )
        print("[debug] Nothing to export — stopping before creating any folders.")
        return {
            "database": database_name,
            "run_folder": None,
            "csv_folder": None,
            "json_folder": None,
            "collections": {},
        }

    run_folder = _make_run_folder(database_name, output_folder)
    csv_folder = run_folder / "csv"
    json_folder = run_folder / "json"

    summary = {
        "database": database_name,
        "run_folder": str(run_folder),
        "csv_folder": str(csv_folder),
        "json_folder": str(json_folder),
        "collections": {},
    }

    for name in collections:
        print(f"[debug] --- Exporting collection '{name}' ---")

        client = _get_client()
        try:
            doc_count = client[database_name][name].count_documents({})
            print(f"[debug] '{name}' count_documents = {doc_count}")
        except PyMongoError as e:
            print(f"[debug] Failed to count documents in '{name}': {e}")
            raise RuntimeError(f"Failed to count documents in '{name}': {e}") from e
        finally:
            client.close()

        json_path = export_collection_to_json(database_name, name, str(json_folder))
        csv_path = export_collection_to_csv(database_name, name, str(csv_folder))

        summary["collections"][name] = {
            "json": json_path,
            "csv": csv_path,
            "doc_count": doc_count,
        }

    print(f"[debug] === Export complete: {len(collections)} collection(s) ===")
    return summary
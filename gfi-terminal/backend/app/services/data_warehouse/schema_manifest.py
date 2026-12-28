"""Immutable release schema. Changes require a separately reviewed manifest."""
import hashlib
import json
from pathlib import Path

import duckdb

VERSION = 3


def snapshot(db):
    def rows(query):
        return [list(row) for row in db.execute(query + """
            WHERE database_name=current_database() AND schema_name='main' ORDER BY ALL
        """).fetchall()]

    tables = {name for name, in db.sql("SHOW TABLES").fetchall()}
    versions = db.sql("SELECT version FROM warehouse_schema").fetchall() if "warehouse_schema" in tables else []
    if versions != [(VERSION,)] and "warehouse_schema" in tables:
        raise ValueError("Invalid warehouse schema version")
    if db.execute("SELECT 1 FROM duckdb_functions() WHERE function_name='duckdb_triggers'").fetchone():
        raise ValueError("Trigger-capable catalog requires a reviewed contract")
    objects = {}
    for catalog, fields in {
        "schemas": "schema_name", "tables": "schema_name,table_name",
        "sequences": "schema_name,sequence_name,sql", "views": "schema_name,view_name,sql",
        "functions": "schema_name,function_name,function_type,macro_definition",
        "types": "schema_name,type_name,logical_type",
    }.items():
        condition = "" if catalog == "sequences" else "AND NOT internal"
        objects[catalog] = [list(r) for r in db.execute(
            f"SELECT {fields} FROM duckdb_{catalog}() WHERE database_name=current_database() {condition} ORDER BY ALL"
        ).fetchall()]
    return {
        "objects": objects,
        "version": versions[0][0] if versions else 1,
        "columns": rows("""SELECT table_name,column_index,column_name,data_type,is_nullable,column_default
                            FROM duckdb_columns()"""),
        "constraints": rows("""SELECT table_name,constraint_type,constraint_text,
                            CAST(constraint_column_names AS VARCHAR) FROM duckdb_constraints()"""),
        "indexes": rows("""SELECT table_name,index_name,is_unique,is_primary,expressions,sql
                           FROM duckdb_indexes()"""),
    }


CONTRACT_HASH = "e936b48f5937b7ab6341098e1b09847f1ab3ef12b3704818f632f937b6d5db0b"


def contract(catalog):
    raw = Path(__file__).with_name("schema_v3.json").read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(raw).hexdigest() != CONTRACT_HASH:
        raise ValueError("Untrusted release contract")
    return json.loads(raw)[int(catalog)]


def inspect(path):
    with duckdb.connect(str(path), read_only=True) as db:
        return snapshot(db)


def validate(candidate, baseline):
    expected = contract(any(row[0] == "stock_identity_history" for row in baseline["columns"]))
    if candidate["version"] != VERSION or baseline["version"] not in (1, VERSION):
        raise ValueError("Schema version mismatch")
    for key in ("columns", "constraints", "objects"):
        if candidate[key] != expected[key]:
            raise ValueError("Schema mismatch: " + key)
    if candidate["indexes"] != baseline["indexes"] or candidate["indexes"] != expected["indexes"]:
        raise ValueError("Index changes require a separate migration")

"""Small SQL helper: connect to the database and run the named queries in sql/kpi_queries.sql."""
import re
import sqlite3
import pandas as pd
from config import ROOT, DB_PATH

_QUERY_FILE = ROOT / "sql" / "kpi_queries.sql"


def connect(path=DB_PATH) -> sqlite3.Connection:
    con = sqlite3.connect(path, check_same_thread=False)
    con.execute("PRAGMA foreign_keys = ON")
    return con


def named_queries() -> dict:
    """Parse '-- name: x' blocks into {name: sql}."""
    text = _QUERY_FILE.read_text(encoding="utf-8")
    out = {}
    for block in re.split(r"^-- name:\s*", text, flags=re.M)[1:]:
        name, _, body = block.partition("\n")
        sql = "\n".join(l for l in body.splitlines() if not l.strip().startswith("--")).strip()
        out[name.strip()] = sql.rstrip(";")
    return out


def run(name: str, con=None, params=()) -> pd.DataFrame:
    own = con is None
    con = con or connect()
    try:
        return pd.read_sql_query(named_queries()[name], con, params=params)
    finally:
        if own:
            con.close()


if __name__ == "__main__":
    con = connect()
    for n in named_queries():
        df = run(n, con)
        print(f"\n=== {n}  ({len(df)} rows)\n{df.head(8).to_string(index=False)}")

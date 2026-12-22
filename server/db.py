import os
import re
import requests
import json
import threading
import time

from local.settings import IS_LOCAL

# Postgres for the hosted deployment; SQLite (one file in the user's data directory)
# for Smart Labeler Local. Queries are written for Postgres and translated by _sql().
DB_BACKEND = os.getenv("DB_BACKEND", "sqlite" if IS_LOCAL else "postgres").strip().lower()

TAPIS_BASE_URL = os.getenv("TAPIS_BASE_URL", "https://icicleai.tapis.io")

connection_pool = None

if DB_BACKEND == "postgres":
    import psycopg2
    from psycopg2 import pool
    from psycopg2.extras import RealDictCursor

    DB_HOST = os.getenv("DB_HOST", "localhost")
    DB_PORT_STR = os.getenv("DB_PORT", "5432")
    DB_NAME = os.getenv("DB_NAME", "postgres")
    DB_USER = os.getenv("DB_USER", "brijeshnanda")
    DB_PASSWORD = os.getenv("DB_PASSWORD", "")

    DB_PORT = int(DB_PORT_STR)
    DB_POOL_MIN = int(os.getenv("DB_POOL_MIN", "2"))
    DB_POOL_MAX = int(os.getenv("DB_POOL_MAX", "20"))

    print(f"connecting to database at {DB_HOST}:{DB_PORT} (db={DB_NAME}, user={DB_USER})")

    # Retry with backoff: in containerized deployments (e.g. Tapis Pods) this
    # service may start before the database is reachable. A bounded retry avoids
    # an instant crash-loop; on final failure the error names the env vars to set.
    _DB_CONNECT_ATTEMPTS = int(os.getenv("DB_CONNECT_ATTEMPTS", "5"))
    for _attempt in range(1, _DB_CONNECT_ATTEMPTS + 1):
        try:
            connection_pool = pool.ThreadedConnectionPool(
                DB_POOL_MIN,
                DB_POOL_MAX,
                host=DB_HOST,
                port=DB_PORT,
                database=DB_NAME,
                user=DB_USER,
                password=DB_PASSWORD,
            )
            break
        except psycopg2.OperationalError as e:
            if _attempt == _DB_CONNECT_ATTEMPTS:
                raise RuntimeError(
                    f"Could not connect to Postgres at {DB_HOST}:{DB_PORT} after "
                    f"{_DB_CONNECT_ATTEMPTS} attempts. If this is running in a container/pod, "
                    "set DB_HOST, DB_PORT, DB_NAME, DB_USER and DB_PASSWORD environment "
                    "variables to point at the actual database (localhost only works when "
                    f"Postgres runs in the same host/container). Last error: {e}"
                ) from e
            wait = 2 ** (_attempt - 1)
            print(f"database not reachable (attempt {_attempt}/{_DB_CONNECT_ATTEMPTS}), retrying in {wait}s: {e}")
            time.sleep(wait)
    print("done connecting to database")

elif DB_BACKEND == "sqlite":
    import sqlite3
    from local.settings import db_path

    if sqlite3.sqlite_version_info < (3, 35):
        raise RuntimeError(f"SQLite 3.35 or newer is required (this Python has {sqlite3.sqlite_version}).")

    SQLITE_PATH = str(db_path())
    # One connection per thread; writes are serialised so concurrent requests and
    # the job monitor never see "database is locked".
    _sqlite_local = threading.local()
    _sqlite_write_lock = threading.RLock()
    print(f"using SQLite database at {SQLITE_PATH}")

    def _dict_row(cursor, row):
        # Postgres folds unquoted identifiers to lower case and the code reads rows
        # that way (row["srcimgdir"]); SQLite keeps the declared case.
        return {d[0].lower(): row[i] for i, d in enumerate(cursor.description)}

    def _sqlite_conn():
        conn = getattr(_sqlite_local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(SQLITE_PATH, timeout=30)
            conn.row_factory = _dict_row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=30000")
            _sqlite_local.conn = conn
        return conn

else:
    raise RuntimeError(f"Unknown DB_BACKEND {DB_BACKEND!r}; use postgres or sqlite.")


def _sql(querystring):
    """A query written for Postgres, in this backend's dialect."""
    if DB_BACKEND != "sqlite":
        return querystring
    q = querystring.replace("%s", "?")
    q = re.sub(r"\bSERIAL PRIMARY KEY\b", "INTEGER PRIMARY KEY AUTOINCREMENT", q)
    # A SERIAL column that is not the key only fed LASTVAL(); SQLite has rowid.
    q = re.sub(r"\n\s*\w+ SERIAL,", "", q)
    return q


_WRITE = re.compile(r"\s*(INSERT|CREATE|UPDATE|ALTER|DROP|TRUNCATE|DELETE)\b")


def _sqlite_execute(querystring, values):
    conn = _sqlite_conn()
    sql = _sql(querystring)
    normalized = querystring.upper().lstrip()
    if _WRITE.match(normalized):
        with _sqlite_write_lock:
            try:
                cursor = conn.execute(sql, tuple(values) if values is not None else ())
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            return cursor.lastrowid if normalized.startswith("INSERT") else []
    return conn.execute(sql, tuple(values) if values is not None else ()).fetchall()


def add_column(table, column, decl):
    """ALTER TABLE ... ADD COLUMN IF NOT EXISTS, which SQLite lacks."""
    if DB_BACKEND == "sqlite":
        existing = {r["name"].lower() for r in execute_query(f'PRAGMA table_info({table})', None)}
        if column.lower() not in existing:
            execute_query(f"ALTER TABLE {table} ADD COLUMN {column} {decl}", None)
        return
    execute_query(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {decl}", None)


def postgres_only(querystring):
    """Migrations of long-lived Postgres databases; a new SQLite file never needs them."""
    if DB_BACKEND == "postgres":
        execute_query(querystring, None)


def execute_query(querystring, values):
    if DB_BACKEND == "sqlite":
        return _sqlite_execute(querystring, values)
    connection = None
    cursor = None
    try:
        connection = connection_pool.getconn()
        cursor = connection.cursor(cursor_factory=RealDictCursor)
        if values is not None:
            cursor.execute(querystring, values)
        else:
            cursor.execute(querystring)

        normalized = querystring.upper().lstrip()
        if re.match(r'\s*INSERT\b', normalized):
            cursor.execute("SELECT LASTVAL()")
            rows = cursor.fetchone()["lastval"]
            connection.commit()
        elif re.match(r'\s*(CREATE|UPDATE|ALTER|DROP|TRUNCATE|DELETE)\b', normalized):
            connection.commit()
            rows = []
        else:
            rows = [dict(r) for r in cursor.fetchall()]
        return rows
    except psycopg2.InterfaceError:
        # Stale connection (closed by server) — discard it and retry with a fresh one
        if connection:
            try:
                connection_pool.putconn(connection, close=True)
            except Exception:
                pass
            connection = None
        return execute_query(querystring, values)
    except Exception as e:
        if "connection pool exhausted" in str(e):
            print("ran out of connections retrying in .5 secs")
            time.sleep(0.5)
            return execute_query(querystring, values)
        if connection:
            try:
                connection.rollback()
            except Exception:
                pass
        raise
    finally:
        if cursor:
            try:
                cursor.close()
            except Exception:
                pass
        if connection:
            connection_pool.putconn(connection)


print("connection done, start creating tables")

execute_query(
    """CREATE TABLE IF NOT EXISTS "user"(
userid SERIAL PRIMARY KEY,
balance INTEGER,
email TEXT,
username TEXT
)""",
    None,
)

execute_query(
    """CREATE TABLE IF NOT EXISTS pipeline(
pipelineid SERIAL PRIMARY KEY,
pipelineuser INTEGER,
slurmaccount TEXT,
system TEXT,
name TEXT,
type TEXT DEFAULT 'DETECTION',
description TEXT DEFAULT ''
)""",
    None,
)

execute_query(
    """CREATE TABLE IF NOT EXISTS annotator_configuration(
        id SERIAL PRIMARY KEY,
        system TEXT,
        srcImgDir TEXT,
        annotationFilePath TEXT,
        parentpipelineid INTEGER,
        FOREIGN KEY(parentpipelineid) REFERENCES pipeline(pipelineid)
    )""",
    None,
)

execute_query(
    """CREATE TABLE IF NOT EXISTS query_image_configuration(
        id SERIAL PRIMARY KEY,
        objectnessThreshold float DEFAULT 0.1,
        nmsIoUThreshold float DEFAULT 0.5,
        similarityThreshold float DEFAULT 0.2,
        queryImagePath TEXT,
        outputDir TEXT,
        device TEXT,
        method TEXT,
        parentpipelineid INTEGER,
        objectnessThresholdJobId TEXT,
        detectionJobId TEXT,
        system TEXT,
        object_feature_tensor_file_path TEXT,
        is_query_dir BOOLEAN DEFAULT FALSE,
        name TEXT DEFAULT '',
        proposer_ids TEXT DEFAULT '',
        embedder_ids TEXT DEFAULT '',
        is_sahi BOOLEAN DEFAULT FALSE,
        tile_size INTEGER DEFAULT 640,
        overlap_ratio DOUBLE PRECISION DEFAULT 0.1,
        batch_size INTEGER DEFAULT 16,
        proposer_models TEXT DEFAULT '',
        embedder_models TEXT DEFAULT '',
        class_support_paths TEXT DEFAULT '',
        proposal_tensor_paths TEXT DEFAULT '',
        classification_name TEXT DEFAULT '',
        node_count INTEGER DEFAULT 1,
        cores_per_node INTEGER DEFAULT 8,
        memory_mb INTEGER DEFAULT 64800,
        max_minutes INTEGER DEFAULT 210,
        FOREIGN KEY(parentpipelineid) REFERENCES pipeline(pipelineid)
    )""",
    None,
)

for col, defval in [
    ("node_count", "1"),
    ("cores_per_node", "8"),
    ("memory_mb", "64800"),
    ("max_minutes", "210"),
]:
    add_column("query_image_configuration", col, f"INTEGER DEFAULT {defval}")

# The classification job keeps its own name. It used to be written to `name`,
# which the proposal job owns, so submitting a classification renamed the
# proposal configuration it was run against.
add_column("query_image_configuration", "classification_name", "TEXT DEFAULT ''")

execute_query(
    """CREATE TABLE IF NOT EXISTS object_detection(
        detectionid SERIAL PRIMARY KEY,
        srcImgDir TEXT,
        outputDir TEXT,
        annotationFilePath TEXT,
        method TEXT,
        model_ids TEXT,
        cropSize INTEGER,
        device TEXT,
        parentpipeline INTEGER,
        generate_class_supports_job_id TEXT,
        system TEXT DEFAULT 'expanse-tapis',
        class_supports_tensor_file_path TEXT,
        current_query_image_configuration INTEGER,
        name TEXT DEFAULT '',
        crop_sizes TEXT DEFAULT '',
        model_names TEXT DEFAULT '',
        FOREIGN KEY(current_query_image_configuration) REFERENCES query_image_configuration(id),
        FOREIGN KEY(parentpipeline) REFERENCES pipeline(pipelineid)
    )""",
    None,
)

# Migrations for existing databases
add_column("pipeline", "description", "TEXT DEFAULT ''")
add_column("pipeline", "type", "TEXT DEFAULT 'DETECTION'")
# Optional Slurm reservation (--reservation) applied to every Tapis job of the pipeline.
add_column("pipeline", "reservation", "TEXT DEFAULT ''")
postgres_only("ALTER TABLE pipeline DROP CONSTRAINT IF EXISTS pipeline_pipelineuser_fkey")
postgres_only("ALTER TABLE pipeline DROP COLUMN IF EXISTS metadata")
postgres_only("ALTER TABLE object_detection DROP COLUMN IF EXISTS percentcomplete")
add_column("annotator_configuration", "fileType", "TEXT DEFAULT 'default'")
# The Tapis system the annotation FILE lives on. Kept apart from `system`, which
# is the system holding the source IMAGES: the save dialog lets those differ, and
# with one column the file was written to one system and read back from another.
# Empty means "same as system", which is how every pre-existing row behaves.
add_column("annotator_configuration", "annotationSystem", "TEXT DEFAULT ''")
add_column('"user"', "is_admin", "BOOLEAN DEFAULT FALSE")

# ProtoRCD pipelines: the proposal job, the embedding jobs (any number, each
# running one or more models) and the triage dataset/session they feed. Configs
# are stored as JSON text so the forms can grow without a migration per field.
# `id` is SERIAL only because execute_query reads LASTVAL() after every INSERT.
execute_query(
    """CREATE TABLE IF NOT EXISTS protorcd(
        id SERIAL PRIMARY KEY,
        parentpipeline INTEGER UNIQUE REFERENCES pipeline(pipelineid),
        detect_config TEXT DEFAULT '',
        detect_job_id TEXT DEFAULT '',
        embed_jobs TEXT DEFAULT '',
        triage_files TEXT DEFAULT '',
        triage_dataset_id TEXT DEFAULT '',
        triage_dataset_key TEXT DEFAULT '',
        triage_session_id TEXT DEFAULT '',
        triage_config TEXT DEFAULT '',
        review TEXT DEFAULT ''
    )""",
    None,
)
# Tables created before embedding jobs became a list.
add_column("protorcd", "embed_jobs", "TEXT DEFAULT ''")
# ... and before triage could use files the user already had.
add_column("protorcd", "triage_files", "TEXT DEFAULT ''")
# ... and before triage results could be reviewed in the annotator.
add_column("protorcd", "review", "TEXT DEFAULT ''")

# Scripts that run a ProtoRCD stage on the cluster without Tapis. They are fetched by
# id with a plain curl from the cluster, so the id is long and random and the
# scripts hold no secrets. `seq` exists only because execute_query reads LASTVAL()
# after every INSERT.
execute_query(
    """CREATE TABLE IF NOT EXISTS protorcd_script(
        seq SERIAL,
        id TEXT PRIMARY KEY,
        parentpipeline INTEGER REFERENCES pipeline(pipelineid),
        stage TEXT NOT NULL,
        created TEXT NOT NULL,
        config TEXT NOT NULL,
        cluster TEXT NOT NULL,
        outputs TEXT NOT NULL,
        batch TEXT NOT NULL,
        interactive TEXT NOT NULL
    )""",
    None,
)

_default_system = os.getenv("DEFAULT_SYSTEM", "expanse-tapis-static")
postgres_only(f"ALTER TABLE object_detection ALTER COLUMN system SET DEFAULT '{_default_system}'")


def get_username(userid):
    rows = execute_query('SELECT username FROM "user" WHERE userid = %s', (userid,))
    return rows[0]["username"]


def username_to_uid(user):
    rows = execute_query('SELECT userid FROM "user" WHERE username = %s', (user,))
    if rows:
        return rows[0]["userid"]
    try:
        uid = execute_query('INSERT INTO "user" (username) VALUES (%s)', (user,))
    except Exception:
        # Race condition: another request inserted this user concurrently
        rows = execute_query('SELECT userid FROM "user" WHERE username = %s', (user,))
        if rows:
            return rows[0]["userid"]
        raise
    return uid


def is_admin_user(username):
    rows = execute_query('SELECT is_admin FROM "user" WHERE username = %s', (username,))
    return bool(rows and rows[0]["is_admin"])


def is_demo_pipeline(pipeline_id):
    rows = execute_query(
        "SELECT pipelineuser FROM pipeline WHERE pipelineid = %s", (pipeline_id,)
    )
    return bool(rows and rows[0]["pipelineuser"] == 0)


def make_jobdir(dataloc, pipeid, token, js=None):
    if IS_LOCAL:
        raise RuntimeError("make_jobdir uses Tapis and is not available in Smart Labeler Local.")
    if dataloc[-1] == "/":
        dataloc = dataloc[0:-1]
    digidpath = dataloc[0 : dataloc.rfind("/")] + "/harvest_jobs/" + pipeid
    digidpath = digidpath.replace("tapis://", "")
    headers = {"X-Tapis-Token": token, "Content-Type": "application/json"}
    url = f"{TAPIS_BASE_URL}/v3/files/ops/{(digidpath[0 : digidpath.index('/')])}/"
    rdata = {"path": f"{digidpath[digidpath.index('/') + 1 :]}"}
    response = requests.post(url, data=json.dumps(rdata), headers=headers)
    print(response.content)
    if js:
        headers = {"X-Tapis-Token": token}
        url = f"{TAPIS_BASE_URL}/v3/files/ops/{digidpath}/labelled_image_info.json"
        rdata = {"file": f"{str(json.dumps(json.loads(js)))}"}
        print(url)
        print(rdata)
        response = requests.post(url, files=rdata, headers=headers)
        print(response.content)
    return digidpath


def get_object_detection_pipeline(id):
    rows = execute_query(
        """SELECT od.*, (p.pipelineuser = 0) AS is_demo
           FROM object_detection od
           JOIN pipeline p ON od.parentpipeline = p.pipelineid
           WHERE od.parentpipeline = %s""",
        (id,),
    )
    return rows[0] if rows else None

###### Pipeline related queries ######

def create_pipeline(user, data):
    if isinstance(data, str):
        data = json.loads(data)
    userid = username_to_uid(user)
    rows = execute_query(
        "INSERT INTO pipeline (name, pipelineuser, slurmaccount, reservation, type, description) VALUES (%s, %s, %s, %s, %s, %s)",
        (data["name"], userid, data.get("slurmaccount", ""), data.get("reservation", ""), data["type"], data.get("description", "")),
    )
    pipeid = rows
    print(f"created pipeline with id: {pipeid}")
    execute_query(
        "INSERT INTO object_detection (parentpipeline) VALUES (%s)", (pipeid,)
    )
    return str(pipeid)


def get_pipelines(user):
    uid = username_to_uid(user)
    rows = execute_query(
        "SELECT * FROM pipeline WHERE pipelineuser = %s OR pipelineuser = 0 ORDER BY pipelineuser ASC, pipelineid ASC",
        (uid,),
    )
    return rows

def update_pipeline(pipeline_id, user, data):
    update_fields = []
    values = []
    for key, value in data.items():
        if key in ["name", "slurmaccount", "reservation", "type", "description"]:
            update_fields.append(f"{key} = %s")
            values.append(value)
    if not update_fields:
        return False
    values.append(pipeline_id)
    execute_query(
        f"UPDATE pipeline SET {', '.join(update_fields)} WHERE pipelineid = %s",
        tuple(values),
    )
    return True

class PipelineDeleteError(Exception):
    """A pipeline could not be deleted. `message` is safe to show a user."""

    def __init__(self, message, cause=None):
        super().__init__(message)
        self.message = message
        self.cause = cause


def delete_pipeline(pipeline_id, user):
    """
    Remove a pipeline and everything hanging off it, in one transaction.

    Each DELETE used to run as its own committed statement, so a failure part way
    through left the pipeline behind with some of its children already gone — and
    the error was swallowed and reported to the caller as success, which is why a
    pipeline could appear to "not delete" with nothing explaining why. The
    statements are ordered children-first so foreign keys are never violated, and
    anything that still goes wrong is raised rather than hidden.
    """
    statements = (
        ("DELETE FROM protorcd WHERE parentpipeline = %s", (pipeline_id,)),
        ("DELETE FROM protorcd_script WHERE parentpipeline = %s", (pipeline_id,)),
        # object_detection points at query_image_configuration, so it goes first.
        ("DELETE FROM object_detection WHERE parentpipeline = %s", (pipeline_id,)),
        ("DELETE FROM query_image_configuration WHERE parentpipelineid = %s", (pipeline_id,)),
        ("DELETE FROM annotator_configuration WHERE parentpipelineid = %s", (pipeline_id,)),
        ("DELETE FROM pipeline WHERE pipelineid = %s", (pipeline_id,)),
    )

    try:
        deleted = run_transaction(statements)
        if deleted == 0:
            # The pipeline row was already gone. Treat as success so a retry after a
            # half-finished delete does not look like a failure.
            print(f"pipeline {pipeline_id} was already absent at delete time")
        return True
    except Exception as e:
        fk_table = _foreign_key_violation(e)
        if fk_table is not None:
            # Names the table still holding a reference, which is the one piece of
            # information needed to fix this.
            raise PipelineDeleteError(
                f"This pipeline still has data attached to it in \"{fk_table}\", so it cannot "
                f"be removed yet. Nothing was deleted.",
                cause=e,
            ) from e
        print(f"Error deleting pipeline {pipeline_id}: {e}")
        raise PipelineDeleteError(
            "The pipeline could not be deleted because the database refused the "
            "request. Nothing was deleted.",
            cause=e,
        ) from e


def _foreign_key_violation(e):
    """The referencing table's name (or "another record") if `e` is a foreign key
    violation, else None."""
    if DB_BACKEND == "postgres":
        if isinstance(e, psycopg2.errors.ForeignKeyViolation):
            return getattr(getattr(e, "diag", None), "table_name", None) or "another record"
        return None
    if isinstance(e, sqlite3.IntegrityError) and "FOREIGN KEY" in str(e).upper():
        return "another record"
    return None


def run_transaction(statements):
    """Run (query, values) pairs as one transaction; returns the last statement's rowcount."""
    if DB_BACKEND == "sqlite":
        conn = _sqlite_conn()
        with _sqlite_write_lock:
            try:
                cursor = None
                for querystring, values in statements:
                    cursor = conn.execute(_sql(querystring), values)
                conn.commit()
                return cursor.rowcount if cursor else 0
            except Exception:
                conn.rollback()
                raise

    connection = None
    cursor = None
    try:
        connection = connection_pool.getconn()
        cursor = connection.cursor(cursor_factory=RealDictCursor)
        for querystring, values in statements:
            cursor.execute(querystring, values)
        rowcount = cursor.rowcount
        connection.commit()
        return rowcount
    except Exception:
        if connection:
            try:
                connection.rollback()
            except Exception:
                pass
        raise
    finally:
        if cursor:
            try:
                cursor.close()
            except Exception:
                pass
        if connection:
            connection_pool.putconn(connection)

###################################################

####### Annotator Configuration ###################

def create_annotator_configuration(pipeline_id, data):
    return execute_query(
        "INSERT INTO annotator_configuration (system, srcImgDir, annotationFilePath, parentpipelineid, fileType, annotationSystem) VALUES (%s, %s, %s, %s, %s, %s)",
        (
            data.get("system", ""),
            data.get("srcImgDir", ""),
            data.get("annotationFilePath", ""),
            pipeline_id,
            data.get("fileType", "default"),
            data.get("annotationSystem", ""),
        ),
    )


def get_annotator_configuration(pipeline_id):
    rows = execute_query(
        "SELECT * FROM annotator_configuration WHERE parentpipelineid = %s ORDER BY id DESC LIMIT 1",
        (pipeline_id,),
    )
    return rows[0] if rows else None


def get_all_annotator_configurations(pipeline_id):
    return execute_query(
        "SELECT * FROM annotator_configuration WHERE parentpipelineid = %s ORDER BY id ASC",
        (pipeline_id,),
    )


def get_annotator_configuration_by_id(config_id):
    rows = execute_query(
        "SELECT * FROM annotator_configuration WHERE id = %s", (config_id,)
    )
    return rows[0] if rows else None


def update_annotator_configuration(config_id, updates):
    update_fields, values = [], []
    for key, value in updates.items():
        if key in ["system", "srcImgDir", "annotationFilePath", "fileType", "annotationSystem"]:
            update_fields.append(f"{key} = %s")
            values.append(value)
    if not update_fields:
        return False
    values.append(config_id)
    execute_query(
        f"UPDATE annotator_configuration SET {', '.join(update_fields)} WHERE id = %s",
        tuple(values),
    )
    return True


def delete_annotator_configuration(config_id):
    execute_query("DELETE FROM annotator_configuration WHERE id = %s", (config_id,))
    return True

##################################################

def set_preprocessed(pipeline, dataloc, geoloc, shploc, csvloc, token):
    jobdir = make_jobdir(dataloc, pipeline, token)
    execute_query(
        "UPDATE pipeline SET jobdir=%s, currentdata=%s, inputdata=%s WHERE pipelineid = %s",
        (jobdir, dataloc, dataloc, pipeline),
    )
    execute_query(
        "UPDATE preprocess SET geospatialdata=%s, shapefile=%s, csv=%s WHERE parentpipeline=%s",
        (geoloc, shploc, csvloc, pipeline),
    )


def get_pipeline_system(pipeline):
    rows = execute_query("SELECT system FROM pipeline WHERE pipelineid = %s", (pipeline,))
    return rows[0]["system"] if rows else None


def get_gpus(pipeline):
    rows = execute_query(
        "SELECT gpus FROM training WHERE parentpipeline = %s", (pipeline,)
    )
    return rows[0]["gpus"]


def is_user_pipeline(pipeline, user):
    uid = username_to_uid(user)
    rows = execute_query(
        "SELECT * FROM pipeline WHERE pipelineid = %s AND (pipelineuser = %s OR pipelineuser = 0)",
        (pipeline, uid),
    )
    return rows


def get_slurmaccount(digid):
    rows = execute_query(
        "SELECT slurmaccount FROM pipeline WHERE pipelineid = %s", (digid,)
    )
    return rows[0]["slurmaccount"]


def get_reservation(digid):
    rows = execute_query(
        "SELECT reservation FROM pipeline WHERE pipelineid = %s", (digid,)
    )
    return (rows[0]["reservation"] or "").strip() if rows else ""


def get_username_from_pipelineid(pipeline_id):
    rows = execute_query(
        "SELECT pipelineuser FROM pipeline WHERE pipelineid = %s", (pipeline_id,)
    )
    if not rows:
        return None
    userid = rows[0]["pipelineuser"]
    rows = execute_query('SELECT username FROM "user" WHERE userid = %s', (userid,))
    return rows[0]["username"] if rows else None


def create_object_detection_entry(id, data):
    cropSize = 1024
    if "cropSize" not in data or not isinstance(data["cropSize"], int):
        if "cropSize" in data and isinstance(data["cropSize"], str):
            try:
                parsed_list = json.loads(data["cropSize"])
                if isinstance(parsed_list, list) and parsed_list:
                    cropSize = int(parsed_list[0])
            except (json.JSONDecodeError, ValueError, IndexError):
                cropSize = 1024
    else:
        cropSize = data["cropSize"]

    execute_query(
        "UPDATE object_detection SET system = %s, srcImgDir = %s, annotationFilePath = %s, model_ids = %s, method = %s, device = %s, outputDir = %s, cropSize = %s, name = %s, crop_sizes = %s, model_names = %s WHERE parentpipeline = %s",
        (
            data["system"],
            data["srcImgDir"],
            data["annotationFilePath"],
            data["model_ids"],
            data["method"],
            data["device"],
            data["outputDir"],
            cropSize,
            data.get("name", ""),
            data.get("crop_sizes", ""),
            data.get("model_names", ""),
            id,
        ),
    )


def update_object_detection(query_id, updates):
    update_fields = []
    values = []
    for key, value in updates.items():
        if key in [
            "srcImgDir",
            "annotationFilePath",
            "cropSize",
            "device",
            "modelName",
            "method",
            "system",
            "outputDir",
            "class_supports_tensor_file_path",
            "generate_class_supports_job_id",
            "current_query_image_configuration",
            "name",
            "crop_sizes",
        ]:
            update_fields.append(f"{key} = %s")
            values.append(value)
    if not update_fields:
        return False
    values.append(query_id)
    execute_query(
        f"UPDATE object_detection SET {', '.join(update_fields)} WHERE parentpipeline = %s",
        tuple(values),
    )
    return True


def create_query_image_configuration(pipeline_id, query_data):
    rows = execute_query(
        """INSERT INTO query_image_configuration
        (objectnessThreshold, nmsIoUThreshold, similarityThreshold,
        queryImagePath, outputDir, device, proposer_ids, embedder_ids, batch_size, is_sahi, tile_size, overlap_ratio, method, parentpipelineid, system, is_query_dir, name,
        node_count, cores_per_node, memory_mb, max_minutes)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (
            query_data.get("objectnessThreshold", 0.1),
            query_data.get("nmsIoUThreshold", 0.5),
            query_data.get("similarityThreshold", 0.2),
            query_data["queryImagePath"],
            query_data["outputDir"],
            query_data["device"],
            query_data.get("proposer_ids", ""),
            query_data.get("embedder_ids", ""),
            query_data.get("batch_size", 4),
            query_data.get("enableSahi", False),
            query_data.get("tileSize", 960),
            query_data.get("overlap_ratio", 0.25),
            query_data["method"],
            pipeline_id,
            query_data["system"],
            query_data.get("is_query_dir", False),
            query_data.get("name", ""),
            query_data.get("node_count", 1),
            query_data.get("cores_per_node", 8),
            query_data.get("memory_mb", 64800),
            query_data.get("max_minutes", 210),
        ),
    )
    return rows


def get_query_image_configuration(query_id):
    rows = execute_query(
        "SELECT * FROM query_image_configuration WHERE id = %s",
        (str(query_id),),
    )
    return rows[0] if rows else None


def get_all_query_configurations(pipeline_id):
    rows = execute_query(
        "SELECT * FROM query_image_configuration WHERE parentpipelineid = %s",
        (pipeline_id,),
    )
    if not rows:
        return []
    return [
        {
            "id": row["id"],
            "objectnessThreshold": row["objectnessthreshold"],
            "nmsIoUThreshold": row["nmsiouthreshold"],
            "similarityThreshold": row["similaritythreshold"],
            "queryImagePath": row["queryimagepath"],
            "outputDir": row["outputdir"],
            "device": row["device"],
            "method": row["method"],
            "objectnessThresholdJobId": row["objectnessthresholdjobid"],
            "detectionJobId": row["detectionjobid"],
            "system": row["system"],
            "object_feature_tensor_file_path": row["object_feature_tensor_file_path"],
            "name": row["name"],
            "classification_name": row.get("classification_name", ""),
            "proposer_ids": row["proposer_ids"],
            "embedder_ids": row["embedder_ids"],
            "is_sahi": row["is_sahi"],
            "tile_size": row["tile_size"],
            "overlap_ratio": row["overlap_ratio"],
            "batch_size": row["batch_size"],
            "proposer_models": row.get("proposer_models", ""),
            "embedder_models": row.get("embedder_models", ""),
            "class_support_paths": row.get("class_support_paths", ""),
            "proposal_tensor_paths": row.get("proposal_tensor_paths", ""),
            "node_count": row.get("node_count", 1),
            "cores_per_node": row.get("cores_per_node", 8),
            "memory_mb": row.get("memory_mb", 64800),
            "max_minutes": row.get("max_minutes", 210),
        }
        for row in rows
    ]


def update_query_image_configuration(query_id, updates):
    update_fields = []
    values = []
    for key, value in updates.items():
        if key in [
            "objectnessThreshold",
            "nmsIoUThreshold",
            "similarityThreshold",
            "queryImagePath",
            "device",
            "proposer_ids",
            "embedder_ids",
            "proposer_models",
            "embedder_models",
            "batch_size",
            "is_sahi",
            "tile_size",
            "overlap_ratio",
            "method",
            "system",
            "outputDir",
            "object_feature_tensor_file_path",
            "detectionJobId",
            "objectnessThresholdJobId",
            "is_query_dir",
            "name",
            "classification_name",
            "class_support_paths",
            "proposal_tensor_paths",
            "node_count",
            "cores_per_node",
            "memory_mb",
            "max_minutes",
        ]:
            update_fields.append(f"{key} = %s")
            values.append(value)
    if not update_fields:
        return False
    values.append(query_id)
    execute_query(
        f"UPDATE query_image_configuration SET {', '.join(update_fields)} WHERE id = %s",
        tuple(values),
    )
    return True


def get_latest_query_image_configuration_id(parentpipeid):
    rows = execute_query(
        "SELECT id FROM query_image_configuration WHERE parentpipelineid = %s ORDER BY id DESC LIMIT 1",
        (parentpipeid,),
    )
    return rows[0]["id"] if rows else None


####### ProtoRCD ##################################

# JSON fields and their value when unset. embed_jobs is a list of
# {"job_id", "config", "submitted"}, oldest first.
_PROTORCD_JSON_FIELDS = {"detect_config": dict, "embed_jobs": list, "triage_files": dict, "triage_config": dict,
                         "review": dict}
_PROTORCD_FIELDS = (
    "detect_config", "detect_job_id", "embed_jobs", "triage_files",
    "triage_dataset_id", "triage_dataset_key", "triage_session_id", "triage_config", "review",
)


def get_protorcd(pipeline_id):
    """The pipeline's ProtoRCD record, with JSON fields decoded (empty when unset)."""
    rows = execute_query("SELECT * FROM protorcd WHERE parentpipeline = %s", (pipeline_id,))
    row = dict(rows[0]) if rows else {f: "" for f in _PROTORCD_FIELDS}
    for key, empty in _PROTORCD_JSON_FIELDS.items():
        try:
            value = json.loads(row.get(key) or "null")
        except (TypeError, ValueError):
            value = None
        row[key] = value if isinstance(value, empty) else empty()
    return row


def add_protorcd_embed_job(pipeline_id, job_id, config):
    """Append an embedding job to the pipeline's list, atomically."""
    execute_query(
        "INSERT INTO protorcd (parentpipeline) VALUES (%s) ON CONFLICT (parentpipeline) DO NOTHING",
        (pipeline_id,),
    )
    entry = {"job_id": job_id, "config": config, "submitted": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    if DB_BACKEND == "sqlite":
        execute_query(
            "UPDATE protorcd SET embed_jobs = json_insert(COALESCE(NULLIF(embed_jobs, ''), '[]'), '$[#]', json(%s)) "
            "WHERE parentpipeline = %s",
            (json.dumps(entry), pipeline_id),
        )
        return
    execute_query(
        "UPDATE protorcd SET embed_jobs = (COALESCE(NULLIF(embed_jobs, ''), '[]')::jsonb || %s::jsonb)::text "
        "WHERE parentpipeline = %s",
        (json.dumps([entry]), pipeline_id),
    )


def add_protorcd_script(script_id, pipeline_id, stage, config, cluster, outputs, batch, interactive):
    execute_query(
        "INSERT INTO protorcd_script (id, parentpipeline, stage, created, config, cluster, outputs, batch, interactive) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (script_id, pipeline_id, stage, time.strftime("%Y-%m-%dT%H:%M:%S%z"), json.dumps(config),
         json.dumps(cluster), json.dumps(outputs), batch, interactive),
    )


def get_protorcd_script(script_id):
    rows = execute_query("SELECT * FROM protorcd_script WHERE id = %s", (script_id,))
    return dict(rows[0]) if rows else None


def latest_protorcd_scripts(pipeline_id):
    """The newest script of each stage, without the script bodies."""
    # A window function rather than Postgres's DISTINCT ON, so SQLite runs it too.
    rows = execute_query(
        "SELECT id, stage, created, config, cluster, outputs FROM ("
        "  SELECT id, stage, created, config, cluster, outputs,"
        "         ROW_NUMBER() OVER (PARTITION BY stage ORDER BY created DESC) AS rn"
        "  FROM protorcd_script WHERE parentpipeline = %s"
        ") newest WHERE rn = 1 ORDER BY stage",
        (pipeline_id,),
    )
    return {r["stage"]: {"id": r["id"], "stage": r["stage"], "created": r["created"],
                         "config": json.loads(r["config"]), "cluster": json.loads(r["cluster"]),
                         "outputs": json.loads(r["outputs"])} for r in rows}


def update_protorcd(pipeline_id, updates):
    """Create the pipeline's ProtoRCD row if needed, then set the given fields."""
    execute_query(
        "INSERT INTO protorcd (parentpipeline) VALUES (%s) ON CONFLICT (parentpipeline) DO NOTHING",
        (pipeline_id,),
    )
    fields, values = [], []
    for key, value in updates.items():
        if key not in _PROTORCD_FIELDS:
            continue
        if key in _PROTORCD_JSON_FIELDS and not isinstance(value, str):
            value = json.dumps(value)
        fields.append(f"{key} = %s")
        values.append(value if value is not None else "")
    if not fields:
        return False
    values.append(pipeline_id)
    execute_query(
        f"UPDATE protorcd SET {', '.join(fields)} WHERE parentpipeline = %s",
        tuple(values),
    )
    return True

from pathlib import Path
import psycopg
from artifex.core.settings import Settings

s = Settings(_env_file=Path('.env'))
with psycopg.connect(host=s.postgres_host, port=s.postgres_port, user=s.postgres_user,
                     password=s.postgres_password.get_secret_value(), dbname=s.postgres_db,
                     connect_timeout=10) as conn:
    workspace = 'workspace_jobs_v1'
    print(conn.execute("select status, count(*) from agent_runs where workspace_id=%s group by status order by status", (workspace,)).fetchall())
    print(conn.execute("select run_id, status, created_at from agent_runs where workspace_id=%s and status in ('queued','running') order by created_at desc limit 20", (workspace,)).fetchall())

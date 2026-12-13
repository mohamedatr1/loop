import psycopg

for port in (35600, 35618, 35648, 35682, 35698, 39266, 5432):
    try:
        c = psycopg.connect(f"postgresql://postgres@127.0.0.1:{port}/postgres", connect_timeout=3)
        n = c.execute("select count(*) from executions").scalar()
        print(port, "-> executions:", n)
        c.close()
    except Exception as e:
        print(port, "->", type(e).__name__)

import os

import psycopg

from dotenv import load_dotenv


load_dotenv()


def get_connection():
    return psycopg.connect(
        host=os.environ["MIGRATION_DB_HOST"],
        port=int(os.environ["MIGRATION_DB_PORT"]),
        dbname=os.environ["MIGRATION_DB_NAME"],
        user=os.environ["MIGRATION_DB_USER"],
        password=os.environ["MIGRATION_DB_PASSWORD"],
        connect_timeout=10,
    )

if __name__ == "__main__":

    with get_connection() as conn:

        with conn.cursor() as cur:

            cur.execute(
                "SELECT current_database(), current_user"
            )

            print(cur.fetchone())
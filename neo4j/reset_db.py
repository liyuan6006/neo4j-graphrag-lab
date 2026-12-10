"""Delete all data, constraints and indexes (Neo4j's built-in LOOKUP indexes stay)."""

from db import NEO4J_DATABASE, get_driver


def main():
    with get_driver() as driver, driver.session(database=NEO4J_DATABASE) as session:
        for name in session.run("SHOW CONSTRAINTS YIELD name").value():
            session.run(f"DROP CONSTRAINT `{name}`").consume()
        for name in session.run(
            "SHOW INDEXES YIELD name, type WHERE type <> 'LOOKUP' RETURN name"
        ).value():
            session.run(f"DROP INDEX `{name}`").consume()
        session.run("MATCH (n) DETACH DELETE n").consume()
    print("Database is empty.")


if __name__ == "__main__":
    main()

import os
from pathlib import Path

from dotenv import load_dotenv
from neo4j import GraphDatabase

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

NEO4J_URI = "bolt://localhost:7687"
NEO4J_USERNAME = "neo4j"
NEO4J_DATABASE = "neo4j"


def get_driver():
    password = os.getenv("NEO4J_PASSWORD")
    if not password:
        raise RuntimeError("NEO4J_PASSWORD is missing from .env")

    driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USERNAME, password))
    driver.verify_connectivity()  # fail fast if Neo4j isn't running
    return driver

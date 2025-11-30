from pathlib import Path
import pandas as pd
import time
import logging
import sqlite3

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_RAW_DIR = PROJECT_ROOT / "data" / "raw"
LOGS_DIR = PROJECT_ROOT / "logs"
DB_PATH = PROJECT_ROOT / "inventory.db"

LOGS_DIR.mkdir(parents=True, exist_ok=True)

# Configure logging
logging.basicConfig(
    filename=str(LOGS_DIR / "ingestion_db.log"),
    level=logging.DEBUG,
    format="%(asctime)s - %(levelname)s - %(message)s",
    filemode="a"
)

# Establish a connection to the SQLite database
connection = sqlite3.connect(DB_PATH)

# Function to ingest data into the database
def ingest_db(df: str, table_name: str, connection: sqlite3.Connection):
    '''Ingests a DataFrame into a specified table in the SQLite database.'''
    
    df.to_sql(table_name, connection, if_exists='replace', index=False)

# Function to load raw data from CSV files into the database
def load_raw_data():
    '''Loads raw data from CSV files in the 'data/raw' directory into the SQLite database.'''
    
    logging.info("------- Data Ingestion Started -------")
    start = time.time()
    if not DATA_RAW_DIR.exists():
        logging.warning("Raw data directory %s does not exist.", DATA_RAW_DIR)
        return

    for csv_path in sorted(DATA_RAW_DIR.glob("*.csv")):
        df = pd.read_csv(csv_path)
        logging.info("Ingesting data from %s into database.", csv_path.name)
        table_name = csv_path.stem
        ingest_db(df, table_name, connection)
        logging.info("Data ingested into table %s successfully.", table_name)
    end = time.time()
    total_time = end - start
    logging.info("------- Data Ingestion Completed -------")
    logging.info(f"Total time taken for data ingestion: {total_time} seconds\n")


if __name__ == "__main__":
    load_raw_data()
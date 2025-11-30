from pathlib import Path
import logging
import pandas as pd
import sqlite3

PROJECT_ROOT = Path(__file__).resolve().parents[2]
LOGS_DIR = PROJECT_ROOT / "logs"
DB_PATH = PROJECT_ROOT / "inventory.db"

LOGS_DIR.mkdir(parents=True, exist_ok=True)

# Configure logging
logging.basicConfig(
    filename=str(LOGS_DIR / "eda.log"),
    level=logging.DEBUG,
    format="%(asctime)s - %(levelname)s - %(message)s",
    filemode="a"
)

from .ingestion_db import ingest_db


def create_vendor_summary(conn):
    '''
    This function creates a summary table of vendors by aggregating data from the 'vendor_invoice', 'purchases', 'purchase_prices', 'sales' tables, and adding new columns in the resultant data table.
    '''

    vendor_sales_summary = pd.read_sql("""
        WITH 
        FreightSummary AS ( 
            SELECT
                VendorNumber,
                SUM(Freight) AS FreightCost
            FROM vendor_invoice
            GROUP BY VendorNumber
        ),

        PurchaseSummary AS (
            SELECT 
                p.VendorNumber,
                p.VendorName,
                p.Brand,
                p.Description,
                p.PurchasePrice,
                pp.Price AS ActualPrice,
                pp.Volume,
                SUM(p.Quantity) AS TotalPurchaseQuantity,
                SUM(p.Dollars) AS TotalPurchaseDollars
            FROM purchases AS p
            JOIN purchase_prices AS pp
                ON p.Brand = pp.Brand
            WHERE p.PurchasePrice > 0
            GROUP BY p.VendorNumber, p.VendorName, p.Brand, p.Description, pp.Price, pp.Volume
        ),

        SalesSummary AS (
            SELECT
                VendorNo,
                Brand,
                SUM(SalesDollars) AS TotalSalesDollars,
                SUM(SalesPrice) AS TotalSalesPrice,
                SUM(SalesQuantity) AS TotalSalesQuantity,
                SUM(ExciseTax) AS TotalExciseTax
            FROM sales
            GROUP BY VendorNo, Brand
        )

        SELECT 
            ps.VendorNumber,
            ps.VendorName,
            ps.Brand,
            ps.Description,
            ps.PurchasePrice,
            ps.ActualPrice,
            ps.Volume,
            ps.TotalPurchaseQuantity,
            ps.TotalPurchaseDollars,
            ss.TotalSalesQuantity,
            ss.TotalSalesDollars,
            ss.TotalSalesPrice,
            ss.TotalExciseTax,
            fs.FreightCost
        FROM PurchaseSummary AS ps
        LEFT JOIN SalesSummary AS ss
            ON ps.VendorNumber = ss.VendorNo
            AND ps.Brand = ss.Brand
        LEFT JOIN FreightSummary AS fs
            ON ps.VendorNumber = fs.VendorNumber
        ORDER BY ps.TotalPurchaseDollars DESC;

    """, conn)

    return vendor_sales_summary


def clean_data(df):
    '''
    this function performs data cleaning operations on the provided DataFrame.
    '''
    # change dtype to float
    df['Volume'] = df['Volume'].astype('float64')

    # filling missing NULL values with 0
    df.fillna(0, inplace = True)

    # removing extra spaces from categorical columns
    df['VendorName'] = df['VendorName'].str.strip()
    df['Description'] = df['Description'].str.strip()

    # feature engineering: creating new columns for better analysis
    df['GrossProfitDollars'] = df['TotalSalesDollars'] - df['TotalPurchaseDollars']
    df['ProfitMargin'] = (df['GrossProfitDollars'] / df['TotalSalesDollars']) * 100
    df['StockTurnover'] = df['TotalSalesQuantity'] / df['TotalPurchaseQuantity']
    df['SalesToPurchaseRatio'] = df['TotalSalesDollars'] / df['TotalPurchaseDollars']

    return df

if __name__ == '__main__':
    # creating db connection
    print("Creating database connection.....")
    conn = sqlite3.connect(DB_PATH)

    print("Starting EDA Process.....")
    logging.info("Creating Vendor Summary Table.....")
    summary_df = create_vendor_summary(conn)
    logging.info(summary_df.head())

    print("Cleaning Data.....")
    logging.info("Cleaning Data.....")
    clean_df = clean_data(summary_df)
    logging.info(clean_df.head())

    print("Ingesting Data into DB.....")
    logging.info("Ingesting Data.....")
    ingest_db(clean_df, 'vendor_sales_summary', conn)
    logging.info("Data Ingestion Completed.....!")
    print("EDA Process Completed Successfully!")
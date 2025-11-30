"""Reusable analytics helpers for vendor performance notebooks.

The original exploratory work lives inside the Jupyter notebooks under
``notebooks/``.  This module extracts the reusable logic—SQL reads,
aggregations, KPI calculations, and statistical tests—so notebooks (or
future automated jobs) can simply import functions from here instead of
copy/pasting large code blocks.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Tuple

import numpy as np
import pandas as pd
import sqlite3
from scipy import stats

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DB_PATH = PROJECT_ROOT / "inventory.db"
REPORTS_TABLE_DIR = PROJECT_ROOT / "reports" / "tables"
REPORTS_TABLE_DIR.mkdir(parents=True, exist_ok=True)


def get_connection(db_path: Path | str | None = None) -> sqlite3.Connection:
	"""Return a SQLite connection to the project database."""

	target = Path(db_path) if db_path else DB_PATH
	return sqlite3.connect(target)


def load_vendor_sales_summary(db_path: Path | str | None = None) -> pd.DataFrame:
	"""Load the curated ``vendor_sales_summary`` table from SQLite."""

	with get_connection(db_path) as conn:
		return pd.read_sql("SELECT * FROM vendor_sales_summary", conn)


def filter_profitable_vendors(
	df: pd.DataFrame,
	*,
	min_gross_profit: float = 0.0,
	min_profit_margin: float = 0.0,
	min_sales_qty: float = 0.0,
) -> pd.DataFrame:
	"""Return a copy of *df* keeping only profitable, selling rows."""

	mask = (
		(df["GrossProfitDollars"] > min_gross_profit)
		& (df["ProfitMargin"] > min_profit_margin)
		& (df["TotalSalesQuantity"] > min_sales_qty)
	)
	return df.loc[mask].copy()


@dataclass
class BrandThresholds:
	low_sales_threshold: float
	high_margin_threshold: float


def identify_target_brands(
	df: pd.DataFrame,
	*,
	low_sales_quantile: float = 0.15,
	high_margin_quantile: float = 0.85,
) -> Tuple[pd.DataFrame, BrandThresholds]:
	"""Find brands with low sales but high profit margin."""

	brand_perf = df.groupby("Description").agg(
		TotalSalesDollars=("TotalSalesDollars", "sum"),
		ProfitMargin=("ProfitMargin", "mean"),
	)
	low_sales_threshold = brand_perf["TotalSalesDollars"].quantile(low_sales_quantile)
	high_margin_threshold = brand_perf["ProfitMargin"].quantile(high_margin_quantile)

	targets = brand_perf[
		(brand_perf["TotalSalesDollars"] < low_sales_threshold)
		& (brand_perf["ProfitMargin"] > high_margin_threshold)
	].copy()

	thresholds = BrandThresholds(
		low_sales_threshold=low_sales_threshold,
		high_margin_threshold=high_margin_threshold,
	)
	return targets, thresholds


def top_entities_by_sales(
	df: pd.DataFrame,
	group_col: str,
	value_col: str = "TotalSalesDollars",
	top_n: int = 10,
) -> pd.Series:
	"""Return the top *top_n* groups by aggregated sales."""

	return df.groupby(group_col)[value_col].sum().nlargest(top_n)


def summarize_vendor_purchase_contributions(
	df: pd.DataFrame,
	*,
	top_n: int = 10,
) -> pd.DataFrame:
	"""Aggregate purchase dollars and percentage contribution per vendor."""

	summary = (
		df.groupby("VendorName")
		.agg(
			TotalPurchaseDollars=("TotalPurchaseDollars", "sum"),
			GrossProfitDollars=("GrossProfitDollars", "sum"),
			TotalSalesDollars=("TotalSalesDollars", "sum"),
		)
		.sort_values("TotalPurchaseDollars", ascending=False)
	)

	summary["PurchaseContribution"] = (
		summary["TotalPurchaseDollars"] / summary["TotalPurchaseDollars"].sum()
	) * 100
	summary = summary.head(top_n).copy()
	summary["CumulativeContribution"] = summary["PurchaseContribution"].cumsum()
	return summary


def format_dollars(values: Iterable[float]) -> pd.Series:
	"""Format numeric values into human-readable dollar strings."""

	series = pd.Series(values)

	def _fmt(value: float) -> str:
		if value >= 1_000_000:
			return f"${value / 1_000_000:,.2f}M"
		if value >= 1_000:
			return f"${value / 1_000:,.2f}K"
		return f"${value:,.2f}"

	return series.apply(_fmt)


def add_order_size_bucket(
	df: pd.DataFrame,
	*,
	labels: Tuple[str, str, str] = ("Small", "Medium", "Large"),
) -> pd.DataFrame:
	"""Append an ``OrderSize`` categorical column based on quantity terciles."""

	bucketed = df.copy()
	bucketed["OrderSize"] = pd.qcut(
		bucketed["TotalPurchaseQuantity"],
		q=3,
		labels=labels,
		duplicates="drop",
	)
	bucketed["UnitPurchasePrice"] = (
		bucketed["TotalPurchaseDollars"] / bucketed["TotalPurchaseQuantity"].replace(0, np.nan)
	)
	return bucketed


def bulk_pricing_summary(df_with_buckets: pd.DataFrame) -> pd.Series:
	"""Return mean unit purchase price per order-size bucket."""

	return df_with_buckets.groupby("OrderSize")["UnitPurchasePrice"].mean()


def unsold_inventory_summary(df: pd.DataFrame) -> Tuple[float, pd.DataFrame]:
	"""Compute total and per-vendor unsold inventory value."""

	working = df.copy()
	working["UnsoldInventoryValue"] = (
		(working["TotalPurchaseQuantity"] - working["TotalSalesQuantity"])
		* working["PurchasePrice"]
	)
	vendor_breakdown = (
		working.groupby("VendorName")["UnsoldInventoryValue"].sum().sort_values(ascending=False)
	)
	return working["UnsoldInventoryValue"].sum(), vendor_breakdown.to_frame()


def confidence_interval(data: pd.Series, confidence: float = 0.95) -> Tuple[float, float, float]:
	"""Return (mean, lower, upper) for the specified confidence interval."""

	series = data.dropna()
	if series.empty:
		raise ValueError("Series must contain at least one non-null value")
	mean_val = series.mean()
	std_err = series.std(ddof=1) / np.sqrt(series.count())
	t_critical = stats.t.ppf((1 + confidence) / 2, df=series.count() - 1)
	margin = t_critical * std_err
	return mean_val, mean_val - margin, mean_val + margin


def profit_margin_confidence_intervals(
	df: pd.DataFrame,
	*,
	top_quantile: float = 0.75,
	low_quantile: float = 0.25,
	confidence: float = 0.95,
) -> dict:
	"""Return confidence intervals for top vs low performing vendors."""

	top_threshold = df["TotalSalesDollars"].quantile(top_quantile)
	low_threshold = df["TotalSalesDollars"].quantile(low_quantile)

	top = df.loc[df["TotalSalesDollars"] >= top_threshold, "ProfitMargin"].dropna()
	low = df.loc[df["TotalSalesDollars"] <= low_threshold, "ProfitMargin"].dropna()

	top_ci = confidence_interval(top, confidence)
	low_ci = confidence_interval(low, confidence)

	return {
		"top": {"mean": top_ci[0], "lower": top_ci[1], "upper": top_ci[2]},
		"low": {"mean": low_ci[0], "lower": low_ci[1], "upper": low_ci[2]},
		"top_threshold": top_threshold,
		"low_threshold": low_threshold,
	}


def ttest_profit_margins(
	df: pd.DataFrame,
	*,
	top_quantile: float = 0.75,
	low_quantile: float = 0.25,
	alpha: float = 0.05,
) -> dict:
	"""Perform Welch's t-test comparing profit margins for top vs low vendors."""

	top_threshold = df["TotalSalesDollars"].quantile(top_quantile)
	low_threshold = df["TotalSalesDollars"].quantile(low_quantile)

	top = df.loc[df["TotalSalesDollars"] >= top_threshold, "ProfitMargin"].dropna()
	low = df.loc[df["TotalSalesDollars"] <= low_threshold, "ProfitMargin"].dropna()

	t_stat, p_value = stats.ttest_ind(top, low, equal_var=False)
	reject_null = p_value < alpha
	return {
		"t_stat": t_stat,
		"p_value": p_value,
		"alpha": alpha,
		"reject_null": reject_null,
	}


def save_vendor_sales_summary(df: pd.DataFrame, filename: str = "vendor_sales_summary.csv") -> Path:
	"""Write a DataFrame to ``reports/tables`` and return the path."""

	out_path = REPORTS_TABLE_DIR / filename
	df.to_csv(out_path, index=False)
	return out_path


__all__ = [
	"BrandThresholds",
	"add_order_size_bucket",
	"bulk_pricing_summary",
	"confidence_interval",
	"filter_profitable_vendors",
	"format_dollars",
	"get_connection",
	"identify_target_brands",
	"load_vendor_sales_summary",
	"profit_margin_confidence_intervals",
	"save_vendor_sales_summary",
	"summarize_vendor_purchase_contributions",
	"top_entities_by_sales",
	"ttest_profit_margins",
	"unsold_inventory_summary",
]


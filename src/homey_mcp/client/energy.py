import logging
import random
from typing import Any, Dict, Optional
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)


def demo_report(days: float) -> Dict[str, Any]:
    """Random report in the shape of a real Homey energy report."""
    imported = round(random.uniform(8, 20) * days, 3)
    washer, tv = round(imported * 0.3, 3), round(imported * 0.1, 3)
    return {
        "electricity": {
            "importedPeriod": imported,
            "exportedPeriod": round(random.uniform(0, 5) * days, 3),
            "generatedPeriod": round(random.uniform(0, 10) * days, 3),
            "consumedPeriod": round(washer + tv, 3),
            "importedPrice": round(imported * 0.3, 2),
            "exportedPrice": None,
            "devices": {"consumed": {
                "device1": {"name": "Washing Machine", "period": washer, "price": round(washer * 0.3, 2)},
                "device3": {"name": "TV", "period": tv, "price": round(tv * 0.3, 2)},
            }},
        },
        "gas": {"importedPeriod": round(random.uniform(1, 5) * days, 3), "importedPrice": None},
        "water": {"importedPeriod": round(random.uniform(0.1, 0.3) * days, 3), "importedPrice": None},
    }


class EnergyAPI:
    def __init__(self, client):
        self.client = client

    async def get_energy_state(self) -> Dict[str, Any]:
        """Get energy manager state."""
        if self.client.config.offline_mode or self.client.config.demo_mode:
            return {
                "available": True,
                "currency": "EUR",
                "electricityPriceFixed": 0.30,
                "gasPriceFixed": 1.20,
                "waterPriceFixed": 2.50
            }

        try:
            response = await self.client.session.get("/api/manager/energy/state")
            response.raise_for_status()
            return response.json()
        except Exception as e:
            logger.error(f"Error getting energy state: {e}")
            raise

    async def get_energy_live_report(self, zone: Optional[str] = None) -> Dict[str, Any]:
        """Get live energy report."""
        if self.client.config.offline_mode or self.client.config.demo_mode:
            return {
                "totalConsumed": {"W": round(random.uniform(500, 2000), 1)},
                "totalCumulative": {"W": round(random.uniform(500, 2000), 1)},
                "totalGenerated": {"W": 0},
                "items": [
                    {"type": "device", "id": "device1", "name": "Washing Machine", "values": {"W": round(random.uniform(100, 500), 1)}},
                    {"type": "device", "id": "device3", "name": "TV", "values": {"W": round(random.uniform(20, 80), 1)}},
                ],
            }

        try:
            params = {"zone": zone} if zone else {}
            response = await self.client.session.get("/api/manager/energy/live", params=params)
            response.raise_for_status()
            return response.json()
        except Exception as e:
            logger.error(f"Error getting live energy report: {e}")
            raise

    async def get_energy_report_day(self, date: str, cache: Optional[str] = None) -> Dict[str, Any]:
        """Get daily energy report."""
        if self.client.config.offline_mode or self.client.config.demo_mode:
            return demo_report(1)

        try:
            params = {"date": date}
            if cache:
                params["cache"] = cache
            response = await self.client.session.get("/api/manager/energy/report/day", params=params)
            response.raise_for_status()
            return response.json()
        except Exception as e:
            logger.error(f"Error getting daily energy report: {e}")
            raise

    async def get_energy_report_week(self, iso_week: str, cache: Optional[str] = None) -> Dict[str, Any]:
        """Get weekly energy report."""
        if self.client.config.offline_mode or self.client.config.demo_mode:
            return demo_report(7)

        try:
            params = {"isoWeek": iso_week}
            if cache:
                params["cache"] = cache
            response = await self.client.session.get("/api/manager/energy/report/week", params=params)
            response.raise_for_status()
            return response.json()
        except Exception as e:
            logger.error(f"Error getting weekly energy report: {e}")
            raise

    async def get_energy_report_month(self, year_month: str, cache: Optional[str] = None) -> Dict[str, Any]:
        """Get monthly energy report."""
        if self.client.config.offline_mode or self.client.config.demo_mode:
            return demo_report(30)

        try:
            params = {"yearMonth": year_month}
            if cache:
                params["cache"] = cache
            response = await self.client.session.get("/api/manager/energy/report/month", params=params)
            response.raise_for_status()
            return response.json()
        except Exception as e:
            logger.error(f"Error getting monthly energy report: {e}")
            raise

    async def get_energy_reports_available(self) -> Dict[str, Any]:
        """Get available energy reports."""
        if self.client.config.offline_mode or self.client.config.demo_mode:
            today = datetime.now()
            return {
                "days": [(today - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(30)],
                "weeks": [f"{(today - timedelta(weeks=i)).isocalendar()[0]}-W{(today - timedelta(weeks=i)).isocalendar()[1]:02d}" for i in range(12)],
                "months": [(today - timedelta(days=30*i)).strftime("%Y-%m") for i in range(12)]
            }

        try:
            response = await self.client.session.get("/api/manager/energy/reports/available")
            response.raise_for_status()
            return response.json()
        except Exception as e:
            logger.error(f"Error getting available reports: {e}")
            raise

    async def get_energy_report_hour(self, date_hour: str, cache: Optional[str] = None) -> Dict[str, Any]:
        """Get the report of one hour (YYYY-MM-DD-HH, local time). Homey keeps it inside the report of that day."""
        if self.client.config.offline_mode or self.client.config.demo_mode:
            return demo_report(1 / 24)

        # shortcut: local time of this machine, use the Homey's own timezone if they ever differ
        start = datetime.strptime(date_hour, "%Y-%m-%d-%H").astimezone(timezone.utc)
        report = await self.get_energy_report_day(date_hour[:10], cache)
        hour = report.get("subReports", {}).get(start.strftime("%Y-%m-%dT%H:%M:%S.000Z"))
        if hour is None:
            raise ValueError(f"No energy report for {date_hour}")
        return hour

    async def get_energy_report_year(self, year: str, cache: Optional[str] = None) -> Dict[str, Any]:
        """Get yearly energy report."""
        if self.client.config.offline_mode or self.client.config.demo_mode:
            return demo_report(365)

        try:
            params = {"year": year}
            if cache:
                params["cache"] = cache
            response = await self.client.session.get("/api/manager/energy/report/year", params=params)
            response.raise_for_status()
            return response.json()
        except Exception as e:
            logger.error(f"Error getting yearly energy report: {e}")
            raise

    async def get_energy_currency(self) -> str:
        """Get the currency code, e.g. EUR."""
        if self.client.config.offline_mode or self.client.config.demo_mode:
            return "EUR"

        try:
            response = await self.client.session.get("/api/manager/energy/currency")
            response.raise_for_status()
            return response.json()
        except Exception as e:
            logger.error(f"Error getting energy currency: {e}")
            raise

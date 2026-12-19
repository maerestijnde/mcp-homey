import logging
import random
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

DEMO_VALUES = {"temperature": (18, 24), "dim": (0, 1), "power": (10, 100)}


class InsightsAPI:
    def __init__(self, client):
        self.client = client

    async def get_insights_logs(self) -> Dict[str, Any]:
        """Get all insights logs."""
        if self.client.config.offline_mode or self.client.config.demo_mode:
            # Demo data for insights logs
            return {
                "light1.onoff": {
                    "id": "onoff",
                    "uri": "homey:device:light1",
                    "name": "Living Room Lamp - On/Off",
                    "type": "boolean",
                    "units": "",
                    "decimals": 0
                },
                "light1.dim": {
                    "id": "dim", 
                    "uri": "homey:device:light1",
                    "name": "Living Room Lamp - Brightness",
                    "type": "number",
                    "units": "%",
                    "decimals": 1
                },
                "sensor1.measure_temperature": {
                    "id": "measure_temperature",
                    "uri": "homey:device:sensor1", 
                    "name": "Temperature Sensor - Temperature",
                    "type": "number",
                    "units": "°C",
                    "decimals": 1
                },
                "socket1.measure_power": {
                    "id": "measure_power",
                    "uri": "homey:device:socket1",
                    "name": "Desk Socket - Power",
                    "type": "number", 
                    "units": "W",
                    "decimals": 1
                }
            }

        try:
            # Try both V2 and V3 API endpoints
            endpoints_to_try = [
                "/api/manager/insights/log",      # V3 format
                "/api/manager/insights/log/"      # V2 format
            ]
            
            raw_data = None
            for endpoint in endpoints_to_try:
                try:
                    response = await self.client.session.get(endpoint)
                    if response.status_code == 200:
                        raw_data = response.json()
                        logger.debug(f"Successfully got insights logs from {endpoint}")
                        break
                except Exception as e:
                    logger.debug(f"Endpoint {endpoint} failed: {e}")
                    continue
            
            if raw_data is None:
                logger.warning("No insights log endpoint worked")
                return {}
            
            # Handle both list and dict responses
            if isinstance(raw_data, list):
                # Convert list to dict format for consistent handling using NEW format
                logs_dict = {}
                for log in raw_data:
                    if isinstance(log, dict) and "id" in log and "ownerUri" in log:
                        # NEW FORMAT: Extract device ID and capability from the structured data
                        full_id = log.get("id", "")
                        owner_uri = log.get("ownerUri", "")
                        capability = log.get("ownerId", "")
                        device_name = log.get("ownerName", "Unknown")
                        
                        # Extract device ID from ownerUri (homey:device:xxxxx)
                        uri_parts = owner_uri.split(":")
                        device_id = uri_parts[-1] if len(uri_parts) > 2 else "unknown"
                        
                        # Create a simple key for easier access
                        key = f"{device_id}.{capability}"
                        
                        logs_dict[key] = {
                            "id": capability,  # Just the capability name
                            "full_id": full_id,  # Full insights ID for API calls
                            "uri": owner_uri,  # Device URI
                            "name": f"{device_name} - {log.get('title', capability)}",
                            "type": log.get("type", "unknown"),
                            "units": log.get("units", ""),
                            "decimals": log.get("decimals", 1),
                            "lastValue": log.get("lastValue", None)
                        }
                        
                return logs_dict
            else:
                # Already a dict
                return raw_data
                
        except Exception as e:
            logger.error(f"Error getting insights logs: {e}")
            raise

    async def get_insights_state(self) -> Dict[str, Any]:
        """Get insights manager state."""
        if self.client.config.offline_mode or self.client.config.demo_mode:
            return {
                "enabled": True,
                "version": "1.0.0",
                "storage": {
                    "used": 1024 * 1024 * 50,  # 50MB
                    "total": 1024 * 1024 * 1024,  # 1GB
                }
            }

        try:
            response = await self.client.session.get("/api/manager/insights/state")
            response.raise_for_status()
            return response.json()
        except Exception as e:
            logger.error(f"Error getting insights state: {e}")
            raise

    async def get_insights_log(self, log_id: str) -> Dict[str, Any]:
        """Get specific insights log by ID."""
        if self.client.config.offline_mode or self.client.config.demo_mode:
            logs = await self.get_insights_logs()
            return logs.get(log_id, {})

        try:
            response = await self.client.session.get(f"/api/manager/insights/log/{log_id}")
            response.raise_for_status()
            return response.json()
        except Exception as e:
            logger.error(f"Error getting insights log {log_id}: {e}")
            raise

    async def get_insights_log_entries(self, uri: str, log_id: str, resolution: str = "last24Hours") -> List[Dict[str, Any]]:
        """Entries ({"t": time, "v": value}) of one log, oldest first.

        `resolution` is one of Homey's own periods (lastHour, last24Hours, last7Days, ...); Homey picks the step.
        For on/off logs Homey ignores it and returns the latest 50 changes.
        """
        if self.client.config.offline_mode or self.client.config.demo_mode:
            now = datetime.now(timezone.utc)
            kind = next((k for k in DEMO_VALUES if k in log_id), None)
            low, high = DEMO_VALUES[kind] if kind else (0, 100)
            return [
                {"t": (now - timedelta(hours=h)).isoformat(), "v": random.random() < 0.5 if "onoff" in log_id else round(random.uniform(low, high), 2)}
                for h in reversed(range(24))
            ]

        log = urllib.parse.quote(f"{uri}:{log_id}", safe="")
        response = await self.client.session.get(
            f"/api/manager/insights/log/{urllib.parse.quote(uri, safe='')}/{log}/entry", params={"resolution": resolution}
        )
        response.raise_for_status()
        return response.json()["values"]

    async def get_insights_storage_info(self) -> Dict[str, Any]:
        """Get insights storage information."""
        if self.client.config.offline_mode or self.client.config.demo_mode:
            return {
                "used": 1024 * 1024 * 50,  # 50MB
                "total": 1024 * 1024 * 1024,  # 1GB
                "entries": 125000,
                "logs": 25
            }

        try:
            # Try different possible endpoints for storage info
            endpoints = [
                "/api/manager/insights/storage",
                "/api/manager/insights/",
                "/api/manager/insights"
            ]
            
            for endpoint in endpoints:
                try:
                    response = await self.client.session.get(endpoint)
                    if response.status_code == 200:
                        data = response.json()
                        # Check if this looks like storage info
                        if isinstance(data, dict) and any(key in data for key in ["used", "total", "storage", "size"]):
                            return data
                except Exception:
                    continue
            
            # If no storage endpoint works, return estimated info based on logs
            logs = await self.get_insights_logs()
            return {
                "used": len(logs) * 1024 * 100,  # Estimate: 100KB per log
                "total": 1024 * 1024 * 1024,  # Estimate: 1GB total
                "entries": len(logs) * 1000,  # Estimate: 1000 entries per log
                "logs": len(logs)
            }
            
        except Exception as e:
            logger.error(f"Error getting insights storage info: {e}")
            # Return fallback data
            return {
                "used": 0,
                "total": 1024 * 1024 * 1024,  # 1GB
                "entries": 0,
                "logs": 0
            }
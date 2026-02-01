# navigation.py
# Routing and step generation using OSM + OpenRouteService

from __future__ import annotations

import os
from typing import Dict, List, Optional, Tuple

import requests
from dotenv import load_dotenv

try:  # Preferences can also be provided via config.py
    import config  # type: ignore
except ImportError:  
    config = None


load_dotenv()


class Navigation:
    """High-level navigation helper for geocoding + walking directions."""

    # Technopark (Trivandrum) coordinates used until GPS wiring is ready
    DEFAULT_START = {"lat": 8.53044655434516, "lon": 76.99313234140202}
    # Bounding box that roughly covers Thiruvananthapuram city limits (lon/lat order)
    LOCAL_VIEWBOX = "76.80,8.25,77.20,8.70"

    def __init__(self, start_coords: Optional[Dict[str, float]] = None):
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "navARN/1.0 (+https://github.com/)"
        })

        self.start_coords = start_coords or self.DEFAULT_START.copy()
        self.ors_api_key = (
            os.getenv("ORS_API_KEY")
            or getattr(config, "ORS_API_KEY", "")
        )
        self.locationiq_key = (
            os.getenv("LOCATIONIQ_API_KEY")
            or getattr(config, "LOCATIONIQ_API_KEY", "")
        )

        if not self.ors_api_key:
            raise ValueError(
                "Missing ORS_API_KEY. Set it in your environment or config.py"
            )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def set_start_coords(self, lat: float, lon: float) -> None:
        """Update the starting reference point (future GPS hook)."""
        self.start_coords = {"lat": lat, "lon": lon}

    def geocode_place(self, place_name: str) -> Dict[str, float]:
        """Geocode a place name to latitude/longitude using LocationIQ or Nominatim."""
        if not place_name:
            raise ValueError("Destination text cannot be empty")

        attempts = []
        if self.locationiq_key:
            liq_params = {
                "key": self.locationiq_key,
                "q": place_name,
                "format": "json",
                "limit": 1,
                "countrycodes": "IN",
            }
            attempts.append((
                "https://us1.locationiq.com/v1/search",
                {**liq_params, "viewbox": self.LOCAL_VIEWBOX, "bounded": 1}
            ))
            attempts.append(("https://us1.locationiq.com/v1/search", liq_params))

        nominatim_params = {
            "q": place_name,
            "format": "json",
            "limit": 1,
            "addressdetails": 0,
            "countrycodes": "in",
        }
        attempts.append((
            "https://nominatim.openstreetmap.org/search",
            {**nominatim_params, "viewbox": self.LOCAL_VIEWBOX, "bounded": 1}
        ))
        attempts.append(("https://nominatim.openstreetmap.org/search", nominatim_params))

        data: List[Dict[str, str]] = []
        last_error: Optional[Exception] = None
        for url, params in attempts:
            try:
                resp = self.session.get(url, params=params, timeout=10)
                resp.raise_for_status()
                data = resp.json()
            except Exception as exc:  # pragma: no cover - network failure
                last_error = exc
                continue
            if data:
                break

        if not data:
            if last_error:
                raise last_error
            raise LookupError(f"No results found for '{place_name}'")

        hit = data[0]
        return {
            "lat": float(hit["lat"]),
            "lon": float(hit["lon"]),
            "label": hit.get("display_name", place_name)
        }

    def calculate_route(
        self,
        destination_text: str,
        *,
        start_text: Optional[str] = None
    ) -> Dict[str, object]:
        """Geocode destination (and optional start), fetch walking route, return parsed steps."""
        destination = self.geocode_place(destination_text)
        start = (
            self.geocode_place(start_text)
            if start_text
            else self.start_coords
        )

        route_data = self._request_route(start, destination)
        summary = self._extract_summary(route_data)
        steps = self.generate_steps(route_data)

        geometry = route_data["routes"][0].get("geometry")

        return {
            "start": start,
            "destination": destination,
            "summary": summary,
            "steps": steps,
            "geometry": geometry,
        }

    def generate_steps(self, route: Dict) -> List[Dict[str, object]]:
        """Convert ORS steps into a list of simple dicts."""
        steps: List[Dict[str, object]] = []

        try:
            segment_steps = route["routes"][0]["segments"][0]["steps"]
            geometry_container = route["routes"][0].get("geometry")
        except (KeyError, IndexError):  # pragma: no cover - defensive
            return steps

        coordinates: Optional[List[List[float]]] = None
        if isinstance(geometry_container, dict) and "coordinates" in geometry_container:
            coordinates = geometry_container["coordinates"]

        for step in segment_steps:
            way_idx = step.get("way_points", [0, 0])
            start_point = (
                coordinates[way_idx[0]]
                if coordinates and way_idx[0] < len(coordinates)
                else None
            )
            end_point = (
                coordinates[way_idx[1]]
                if coordinates and way_idx[1] < len(coordinates)
                else None
            )

            steps.append({
                "instruction": step.get("instruction", ""),
                "distance_m": step.get("distance", 0.0),
                "duration_s": step.get("duration", 0.0),
                "name": step.get("name"),
                "start": self._coords_dict(start_point),
                "end": self._coords_dict(end_point),
            })

        return steps

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _coords_dict(self, coord_pair: Optional[List[float]]) -> Optional[Dict[str, float]]:
        if not coord_pair:
            return None
        lon, lat = coord_pair
        return {"lat": lat, "lon": lon}

    def _request_route(
        self,
        start: Dict[str, float],
        destination: Dict[str, float]
    ) -> Dict:
        url = "https://api.openrouteservice.org/v2/directions/foot-walking"
        payload = {
            "coordinates": [
                [start["lon"], start["lat"]],
                [destination["lon"], destination["lat"]],
            ],
            "instructions": True,
            "geometry": True,
        }
        headers = {
            "Authorization": self.ors_api_key,
            "Content-Type": "application/json",
        }
        print("Routing from:", start, "to:", destination)
        resp = self.session.post(url, json=payload, headers=headers, timeout=15)
        if not resp.ok:
            print("OpenRouteService error response:", resp.text)
        resp.raise_for_status()
        data = resp.json()

        if "error" in data:
            raise RuntimeError(f"ORS error: {data['error'].get('message')}")
        return data

    def _extract_summary(self, route: Dict) -> Dict[str, float]:
        try:
            summary = route["routes"][0]["summary"]
        except (KeyError, IndexError):  # pragma: no cover - defensive
            return {"distance_m": 0.0, "duration_s": 0.0}

        return {
            "distance_m": summary.get("distance", 0.0),
            "duration_s": summary.get("duration", 0.0)
        }


if __name__ == '__main__':  # pragma: no cover
    nav = Navigation()
    result = nav.calculate_route("Kazhakoottam Railway Station")
    print("Route Summary:")
    print(result["summary"])
    print("\nFirst Instruction:")
    if result["steps"]:
        print(f"  {result['steps'][0]['instruction']}")
    else:
        print("  No steps available")

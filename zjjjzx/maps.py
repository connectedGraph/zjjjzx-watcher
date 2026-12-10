"""地理编码、驾车距离与地图链接。"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from .models import Job


class MapsError(RuntimeError):
    pass


@dataclass(frozen=True)
class Coordinate:
    latitude: float
    longitude: float


@dataclass(frozen=True)
class Route:
    distance_meters: float
    duration_seconds: float | None = None


class BaiduMaps:
    def __init__(self, api_key: str, city: str = "", timeout: float = 10) -> None:
        if not api_key:
            raise ValueError("百度地图 AK 为空")
        self.api_key = api_key
        self.city = city
        self.timeout = timeout

    @classmethod
    def from_config(cls, config: dict) -> BaiduMaps | None:
        maps = config.get("maps", {})
        key = os.environ.get(maps.get("api_key_env", "BAIDU_MAP_AK"), "")
        if not key:
            return None
        return cls(key, maps.get("city", ""), float(maps.get("timeout_seconds", 10)))

    def geocode(self, address: str) -> Coordinate:
        query = urllib.parse.urlencode(
            {"address": address, "city": self.city, "output": "json", "ak": self.api_key}
        )
        payload = self._get(f"https://api.map.baidu.com/geocoding/v3/?{query}")
        result = payload.get("result") or {}
        location = result.get("location") or {}
        try:
            return Coordinate(float(location["lat"]), float(location["lng"]))
        except (KeyError, TypeError, ValueError) as error:
            raise MapsError("地理编码无有效坐标") from error

    def driving(self, origin: Coordinate, destination: Coordinate) -> Route:
        query = urllib.parse.urlencode(
            {
                "origins": f"{origin.latitude},{origin.longitude}",
                "destinations": f"{destination.latitude},{destination.longitude}",
                "ak": self.api_key,
            }
        )
        payload = self._get(f"https://api.map.baidu.com/routematrix/v2/driving?{query}")
        rows = payload.get("result") or []
        if not rows:
            raise MapsError("驾车路线无结果")
        try:
            distance = float(rows[0]["distance"]["value"])
            duration = rows[0].get("duration", {}).get("value")
            return Route(distance, float(duration) if duration is not None else None)
        except (KeyError, TypeError, ValueError) as error:
            raise MapsError("驾车路线数据无效") from error

    def _get(self, url: str) -> dict:
        request = urllib.request.Request(
            url, headers={"User-Agent": "zjjjzx-tool/2.0", "Accept": "application/json"}
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, ValueError) as error:
            raise MapsError(f"百度地图请求失败：{error}") from error
        if payload.get("status") != 0:
            raise MapsError(f"百度地图接口错误：{payload.get('message') or payload.get('status')}")
        return payload


def distance_for_job(job: Job, store, maps: BaiduMaps | None, origin: Coordinate | None) -> float | None:
    """带缓存的需求单驾车距离。"""
    if not maps or not origin or not job.address:
        return None
    cached = store.map_cache(job.address)
    if cached is not None:
        distance = cached.get("distance_meters")
        return float(distance) if distance is not None else None
    try:
        destination = maps.geocode(job.address)
        route = maps.driving(origin, destination)
        store.save_map_cache(job.address, destination.latitude, destination.longitude, route.distance_meters)
        return route.distance_meters
    except MapsError:
        store.save_map_cache(job.address, None, None, None)
        return None


def resolve_origin(config: dict, maps: BaiduMaps | None) -> Coordinate | None:
    origin = config.get("maps", {}).get("origin") or config.get("profile", {}).get("origin")
    if not origin or not maps:
        return None
    try:
        return maps.geocode(origin)
    except MapsError:
        return None


def amap_url(address: str, city: str = "") -> str:
    """高德网页搜索链接，无需 API Key。"""
    params = {"keyword": address}
    if city:
        params["city"] = city
    return "https://uri.amap.com/search?" + urllib.parse.urlencode(params)


def baidu_url(address: str, city: str = "") -> str:
    keyword = f"{city}{address}"
    return "https://map.baidu.com/search/" + urllib.parse.quote(keyword)


def map_url(job: dict | Job, provider: str = "amap") -> str:
    address = job["address"] if isinstance(job, dict) else job.address
    city = job["city"] if isinstance(job, dict) else job.city
    if not address:
        return ""
    return baidu_url(address, city) if provider == "baidu" else amap_url(address, city)

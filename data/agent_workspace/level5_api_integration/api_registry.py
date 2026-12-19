"""Modular registry of public test APIs."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class APIService:
    name: str
    base_url: str
    method: str = "GET"
    auth_env_var: str | None = None
    requires_auth: bool = False


PUBLIC_TEST_SERVICES: dict[str, APIService] = {
    "jsonplaceholder_get": APIService("jsonplaceholder_get", "https://jsonplaceholder.typicode.com/todos/1", "GET"),
    "jsonplaceholder_post": APIService("jsonplaceholder_post", "https://jsonplaceholder.typicode.com/posts", "POST"),
    "rest_countries": APIService("rest_countries", "https://restcountries.com/v3.1/name/india?fields=name,capital,region", "GET"),
    "open_meteo": APIService("open_meteo", "https://api.open-meteo.com/v1/forecast?latitude=28.61&longitude=77.21&current_weather=true", "GET"),
}

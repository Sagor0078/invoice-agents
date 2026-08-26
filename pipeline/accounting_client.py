import requests

from . import config


class AccountingClient:
    def __init__(self, base_url: str = config.ACCOUNTING_API_BASE, api_key: str = config.ACCOUNTING_API_KEY):
        self.base_url = base_url
        self.headers = {"X-API-Key": api_key, "Content-Type": "application/json"}

    def health(self) -> dict:
        return requests.get(f"{self.base_url}/health", timeout=10).json()

    def get_partners(self) -> list[dict]:
        resp = requests.get(f"{self.base_url}/partners", headers=self.headers, timeout=10)
        body = resp.json()
        self._raise_if_unauthorized(resp.status_code, body)
        return body["data"]["partners"]

    def get_tax_codes(self) -> list[dict]:
        resp = requests.get(f"{self.base_url}/tax-codes", headers=self.headers, timeout=10)
        body = resp.json()
        self._raise_if_unauthorized(resp.status_code, body)
        return body["data"]["tax_codes"]

    def create_invoice(self, payload: dict) -> tuple[int, dict]:
        resp = requests.post(f"{self.base_url}/invoices", headers=self.headers, json=payload, timeout=15)
        body = resp.json()
        self._raise_if_unauthorized(resp.status_code, body)
        return resp.status_code, body

    def list_invoices(self) -> list[dict]:
        resp = requests.get(f"{self.base_url}/invoices", headers=self.headers, timeout=10)
        body = resp.json()
        self._raise_if_unauthorized(resp.status_code, body)
        return body["data"]["invoices"]

    def delete_all(self) -> int:
        resp = requests.delete(f"{self.base_url}/invoices", headers=self.headers, timeout=10)
        body = resp.json()
        self._raise_if_unauthorized(resp.status_code, body)
        return body["data"]["removed"]

    @staticmethod
    def _raise_if_unauthorized(status_code: int, body: dict):
        if status_code == 401:
            error = (body or {}).get("error") or {}
            raise PermissionError(
                f"UNAUTHORIZED: {error.get('message', 'invalid API key')} - "
                f"stopping the batch, this is not a per-invoice problem"
            )

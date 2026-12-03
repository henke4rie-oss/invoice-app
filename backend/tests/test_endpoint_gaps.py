import pytest


@pytest.mark.parametrize(
    "path",
    [
        "/api/dashboard/",
        "/api/dashboard/summary",
        "/api/invoices/1/mark-overdue",
        "/api/reminders",
    ],
)
def test_endpoints_reject_requests_without_a_token(client, path):
    assert client.get(path).status_code == 401


def test_new_user_sees_an_empty_dashboard(client, create_user, get_headers):
    _, _, token = create_user()
    headers = get_headers(token)

    dashboard = client.get("/api/dashboard/", headers=headers)
    assert dashboard.status_code == 200
    body = dashboard.json()
    assert body["total_clients"] == 0
    assert body["total_invoices"] == 0
    assert body["total_amount"] == 0
    assert body["total_overdue"] == 0
    assert body["recent_invoices"] == []
    assert body["top_clients"] == []

    summary = client.get("/api/dashboard/summary", headers=headers)
    assert summary.status_code == 200
    assert summary.json() == {
        "total_invoices": 0,
        "by_status": {},
        "outstanding_by_currency": {},
        "overdue_count": 0,
        "reminders_sent_30d": 0,
    }


def test_mark_overdue_unknown_invoice_returns_404(client, create_user, get_headers):
    _, _, token = create_user()
    response = client.get(
        "/api/invoices/999999/mark-overdue", headers=get_headers(token)
    )
    assert response.status_code == 404


def test_reminders_list_is_empty_for_new_user(client, create_user, get_headers):
    _, _, token = create_user()
    response = client.get("/api/reminders", headers=get_headers(token))
    assert response.status_code == 200
    assert response.json() == []

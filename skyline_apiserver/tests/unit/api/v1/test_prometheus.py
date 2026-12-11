# Copyright 2026 OpenStack Skyline Authors
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from fastapi.exceptions import HTTPException

from skyline_apiserver.api.v1 import prometheus

PROJECT_ID = "own-project"
FORGED = (
    'label_replace(tenant_metric{project_id="other-project"}, '
    f'"project_id", "{PROJECT_ID}", "", "")'
)
FORGED_SERIES = {"__name__": "tenant_metric", "project_id": PROJECT_ID}


def _profile(*roles):
    return SimpleNamespace(
        roles=[SimpleNamespace(name=role) for role in roles],
        project=SimpleNamespace(id=PROJECT_ID),
    )


def _prometheus_response(result_type, result):
    return Mock(
        status_code=200,
        json=Mock(
            return_value={
                "status": "success",
                "data": {"resultType": result_type, "result": result},
            }
        ),
    )


async def _query(profile):
    return await prometheus.prometheus_query(query=FORGED, profile=profile)


async def _query_range(profile):
    return await prometheus.prometheus_query_range(
        query=FORGED, start="1", end="3", step="1", profile=profile
    )


@pytest.fixture
def conf():
    with patch("skyline_apiserver.utils.roles.CONF") as roles_conf:
        with patch("skyline_apiserver.api.v1.prometheus.CONF") as prometheus_conf:
            roles_conf.openstack.system_admin_roles = ["admin", "system_admin"]
            roles_conf.openstack.system_reader_roles = ["system_reader"]
            prometheus_conf.default.prometheus_enable_basic_auth = False
            prometheus_conf.default.prometheus_endpoint = "http://prometheus:9090"
            yield


@pytest.fixture
def http():
    with patch(
        "skyline_apiserver.api.v1.prometheus._http_request",
        new_callable=AsyncMock,
    ) as http_request:
        yield http_request


@pytest.mark.asyncio
@pytest.mark.parametrize("roles", [("member",), ("member", "reader", "manager"), ()])
@pytest.mark.parametrize(
    "call, result_type, result",
    [
        (_query, "vector", [{"metric": FORGED_SERIES, "value": [1, "42"]}]),
        (
            _query_range,
            "matrix",
            [{"metric": FORGED_SERIES, "values": [[1, "42"]]}],
        ),
    ],
    ids=["query", "query_range"],
)
async def test_project_users_cannot_query(conf, http, roles, call, result_type, result):
    http.return_value = _prometheus_response(result_type, result)

    with pytest.raises(HTTPException) as exc:
        await call(_profile(*roles))

    assert exc.value.status_code == 403
    http.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["admin", "system_admin", "system_reader"])
async def test_system_users_can_query(conf, http, role):
    http.return_value = _prometheus_response(
        "vector", [{"metric": {"__name__": "up"}, "value": [1, "1"]}]
    )

    ret = await prometheus.prometheus_query(query="up", profile=_profile(role))

    assert ret.data is not None
    assert ret.data.result[0].value == [1, "1"]
    http.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["admin", "system_admin", "system_reader"])
async def test_system_users_can_query_range(conf, http, role):
    http.return_value = _prometheus_response(
        "matrix",
        [{"metric": {"__name__": "up"}, "values": [[1, "1"], [2, "1"]]}],
    )

    ret = await prometheus.prometheus_query_range(
        query="up", start="1", end="2", step="1", profile=_profile(role)
    )

    assert ret.data is not None
    assert ret.data.result[0].value == [[1, "1"], [2, "1"]]
    http.assert_called_once()

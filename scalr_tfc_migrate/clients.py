"""HTTP clients for Terraform Cloud and Scalr APIs."""
import json
import os
import tarfile
import urllib.error
import urllib.request
from typing import Dict, List, Optional
from urllib.parse import urlencode

from scalr_tfc_migrate import errors
from scalr_tfc_migrate.args import MigratorArgs
from scalr_tfc_migrate.console import ConsoleOutput


class APIClient:
    def __init__(self, hostname: str, token: str, api_version: str = "v2"):
        self.hostname = hostname
        self.token = token
        self.api_version = api_version
        self.headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/vnd.api+json",
        }

    def raise_http_error(self, e: urllib.error.HTTPError) -> None:
        raise errors.APIError(e)

    def _encode_filters(self, filters: Optional[Dict] = None) -> str:
        encoded = ''
        if filters:
            encoded = f"?{urlencode(filters)}"
        return encoded

    def get_by_short_url(self, short_url: str):
        return self.make_request(f"https://{self.hostname}/{short_url}")

    def download_cv(self, cv_url: str):
        return self.make_request(f"https://{self.hostname}/{cv_url}", decode=False)

    def make_request(self, url: str, method: str = "GET", data: Dict = None, headers: dict = None, decode: bool = True):
        if data:
            data = json.dumps(data).encode('utf-8')

        req = urllib.request.Request(url, data=data, method=method, headers=headers if headers else self.headers)

        try:
            with urllib.request.urlopen(req) as response:
                if response.code != 204:
                    r = response.read()
                    if not decode:
                        return r

                    return json.loads(r.decode('utf-8'))
                return {}
        except urllib.error.HTTPError as e:
            self.raise_http_error(e)

    def get(self, route: str, filters: Optional[Dict] = None) -> Dict:
        url = f"https://{self.hostname}{self.api_version}{route}{self._encode_filters(filters)}"
        return self.make_request(url)

    def post(self, route: str, data: Dict) -> Dict:
        url = f"https://{self.hostname}{self.api_version}{route}"
        return self.make_request(url, method="POST", data=data)

    def patch(self, route: str, data: Dict) -> Dict:
        url = f"https://{self.hostname}{self.api_version}{route}"
        return self.make_request(url, method="PATCH", data=data)


def normalize_working_directory(working_directory: Optional[str]) -> str:
    """
    TFC/E accepts a working directory written as an absolute path ("/terraform/dev"), but it is
    relative to the repository root. Joined to a local path as it is, it points at the root of
    the filesystem instead of into the downloaded configuration.
    """
    if not working_directory:
        return ""
    normalized = working_directory.strip().replace("\\", "/").lstrip("/")
    while normalized.startswith("./"):
        normalized = normalized[2:].lstrip("/")
    return normalized.rstrip("/")


class TFCClient(APIClient):
    def __init__(self, hostname: str, token: str):
        self.cached_version = None

        if not self.cached_version:
            url = f"https://{hostname}/.well-known/terraform.json"
            well_known = self.make_request(url, method="GET", headers={'Accept': "application/json"})
            self.cached_version = well_known.get("tfe.v2", "/api/v2/")

        super().__init__(hostname, token, self.cached_version)
        # Name -> credentials variable set, or None when runs cannot use it. Checked once per run.
        self.credentials_sets: Dict[str, Optional[Dict]] = {}

    def raise_http_error(self, e: urllib.error.HTTPError) -> None:
        raise errors.TFCAPIError(e)

    def init_backend_secrets(self, args: MigratorArgs):
        to_init = {
            "SCALR_HOSTNAME": args.scalr_hostname,
            "SCALR_TOKEN": args.scalr_token,
        }
        variables_set: List[Dict] = []

        for k, v in to_init.items():
            variables_set.append({
                "type": "vars",
                "attributes": {
                    "key": k,
                    "value": v,
                    "category": "env",
                    "sensitive": True,
                }
            })

        return self.create_variable_set(
            args.tfc_organization, args.credentials_set_name, variables_set
        )

    def get_organization(self, org_name: str) -> Dict:
        return self.get(f"organizations/{org_name}")

    def get_workspaces(self, org_name: str, page: int = 1, project_id: Optional[str] = None,
                       include: Optional[str] = None) -> Dict:
        filters = {
            "page[size]": 100,
            "page[number]": page,
        }
        if project_id:
            filters["filter[project][id]"] = project_id
        if include:
            filters["include"] = include
        return self.get(f"organizations/{org_name}/workspaces", filters)

    def get_all(self, route: str, filters: Optional[Dict] = None) -> List[Dict]:
        """Every item of a paginated listing."""
        items: List[Dict] = []
        page = 1
        while True:
            response = self.get(route, {**(filters or {}), "page[size]": 100, "page[number]": page})
            items.extend(response.get("data", []))
            next_page = response.get("meta", {}).get("pagination", {}).get("next-page")
            if not next_page:
                return items
            page = next_page

    def get_projects(self, org_name: str) -> List[Dict]:
        return self.get_all(f"organizations/{org_name}/projects")

    def get_teams(self, org_name: str) -> List[Dict]:
        return self.get_all(f"organizations/{org_name}/teams")

    def get_team_workspaces(self, workspace_id: str) -> List[Dict]:
        """Team access of a workspace: one entry per team, with its access level and custom permissions."""
        return self.get_all("team-workspaces", {"filter[workspace][id]": workspace_id})

    def get_team_projects(self, project_id: str) -> List[Dict]:
        return self.get_all("team-projects", {"filter[project][id]": project_id})

    def get_run_triggers(self, workspace_id: str, trigger_type: str = "inbound") -> List[Dict]:
        """`inbound`: the workspaces that trigger this one; `outbound`: the workspaces this one triggers."""
        return self.get_all(f"workspaces/{workspace_id}/run-triggers", {"filter[run-trigger][type]": trigger_type})

    def get_remote_state_consumers(self, tf_workspace: Dict) -> List[Dict]:
        """
        The workspaces allowed to read this workspace's state. Empty when the state is shared with the
        whole organization (`global-remote-state`), which the workspace attributes carry instead.
        """
        if tf_workspace["attributes"].get("global-remote-state", False):
            return []
        state_consumers = (tf_workspace.get("relationships") or {}).get("remote-state-consumers")
        if not state_consumers or not (state_consumers.get("links") or {}).get("related"):
            return []
        return self.get_by_short_url(state_consumers["links"]["related"]).get("data") or []

    def get_project(self, org_name: str, project_name: str) -> Optional[Dict]:
        try:
            response = self.get(f"organizations/{org_name}/projects", {"filter[names]": project_name})
            projects = response.get("data", [])
            return projects[0] if projects else None
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise errors.APIError(e)
            return None

    def get_workspace_vars(self, org_name: str, workspace_name: str) -> Dict:
        filters = {
            "filter[workspace][name]": workspace_name,
            "filter[organization][name]": org_name,
        }
        return self.get("vars", filters)

    def get_workspace(self, workspace_id: str) -> Dict:
        return self.get(f"workspaces/{workspace_id}")["data"]

    def list_variable_sets(self, org_name: str, page: int = 1) -> Dict:
        filters = {
            "page[size]": 100,
            "page[number]": page,
        }
        return self.get(f"organizations/{org_name}/varsets", filters)

    def get_workspace_variable_sets(self, workspace_id: str, page: int = 1) -> Dict:
        """
        Variable sets applied to a workspace. TFC resolves the scopes itself here: the response
        also contains the global sets of the organization and the sets attached to the project
        of the workspace, which the organization-wide listing only exposes through relationships.
        """
        filters = {
            "page[size]": 100,
            "page[number]": page,
        }
        return self.get(f"workspaces/{workspace_id}/varsets", filters)

    def get_variable_set(self, varset_id: str, filters: Optional[Dict] = None) -> Dict:
        return self.get(f"varsets/{varset_id}", filters)["data"]

    def get_variable_set_vars(self, varset_id: str, page: int = 1) -> Dict:
        filters = {
            "page[size]": 100,
            "page[number]": page,
        }
        return self.get(f"varsets/{varset_id}/relationships/vars", filters)

    def get_latest_plan(self, tf_workspace: dict, page_size: int = 1) -> Optional[Dict]:
        filters = {"page[size]": page_size}
        runs = self.get(f"workspaces/{tf_workspace['id']}/runs", filters)['data']
        plan = None
        latest_run = None
        if len(runs):
            latest_run = runs[0]
            ConsoleOutput.info(f"Found latest run {latest_run['id']} in status `{latest_run['attributes']['status']}`")
            plan = self.get_run_plan(latest_run['id'])

        if not plan:
            if latest_run:
                ConsoleOutput.info(
                    f"No plan found for {latest_run['id']}, trying to get the plan of the current state file"
                )
            state = self.get_current_state(tf_workspace)
            if state:
                plan = self.get_run_plan(state['relationships']['run']['data']['id'])

        return plan

    def get_current_state(self, tf_workspace: dict) -> Optional[Dict]:
        current_tf_state = tf_workspace["relationships"]["current-state-version"]

        if not current_tf_state or not current_tf_state.get("links"):
            ConsoleOutput.warning("State file is missing")
            return

        current_state_url = current_tf_state["links"]["related"]
        return self.get_by_short_url(current_state_url)["data"]

    def get_run_plan(self, run_id: str) -> Dict:
        try:
            return self.get(f"runs/{run_id}/plan/json-output")
        except Exception:
            ConsoleOutput.info("Skipping: plan file is unavailable")
            return {}

    def get_agent_pool(self, agent_pool_id: str) -> Optional[Dict]:
        """Get TFC agent pool details by ID."""
        try:
            return self.get(f"agent-pools/{agent_pool_id}")
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise errors.APIError(e)
            return None

    def lock_workspace(self, workspace_id: str, reason: str) -> Dict:
        return self.post(f"workspaces/{workspace_id}/actions/lock", {"reason": reason})

    def find_variable_set(self, organization: str, name: str) -> Optional[Dict]:
        """The set with exactly this name: `q` also matches sets whose name only contains it."""
        for var_set in self.get_all(f"organizations/{organization}/varsets", {"q": name}):
            if var_set["attributes"]["name"] == name:
                return var_set
        return None

    def get_credentials_set(self, organization: str, name: str) -> Optional[Dict]:
        """The variable set TFC runs read the Scalr credentials from, or None if it is unusable."""
        if name not in self.credentials_sets:
            self.credentials_sets[name] = self._load_credentials_set(organization, name)
        return self.credentials_sets[name]

    def _load_credentials_set(self, organization: str, name: str) -> Optional[Dict]:
        var_set = self.find_variable_set(organization, name)
        if not var_set:
            ConsoleOutput.warning(
                f"TFC variable set '{name}' with the Scalr credentials does not exist, so TFC runs cannot reach "
                f"Scalr. Run without --skip-backend-secrets to create it, or pass the name of the existing set "
                f"with --credentials-set-name"
            )
            return None

        keys = {variable["attributes"]["key"] for variable in
                self.get_all(f"varsets/{var_set['id']}/relationships/vars")}
        missing = {"SCALR_HOSTNAME", "SCALR_TOKEN"} - keys
        if missing:
            ConsoleOutput.warning(
                f"TFC variable set '{name}' has no {', '.join(sorted(missing))}: TFC runs cannot reach Scalr"
            )
            return None

        relationships = var_set.get("relationships") or {}
        return {
            "id": var_set["id"],
            "global": bool(var_set["attributes"].get("global")),
            "workspaces": {item["id"] for item in (relationships.get("workspaces") or {}).get("data") or []},
            "projects": {item["id"] for item in (relationships.get("projects") or {}).get("data") or []},
        }

    def ensure_credentials_set_applies(self, organization: str, name: str, tf_workspace: Dict) -> bool:
        """
        Make sure a TFC run in this workspace gets the Scalr credentials: a set that is not global
        is attached to the workspace, unless it already applies. False when the set is unusable.
        """
        var_set = self.get_credentials_set(organization, name)
        if not var_set:
            return False

        project = ((tf_workspace.get("relationships") or {}).get("project") or {}).get("data") or {}
        if (var_set["global"] or tf_workspace["id"] in var_set["workspaces"]
                or project.get("id") in var_set["projects"]):
            return True

        ConsoleOutput.info(
            f"TFC variable set '{name}' is not global: applying it to '{tf_workspace['attributes']['name']}' "
            f"so that the run can reach Scalr"
        )
        self.post(f"varsets/{var_set['id']}/relationships/workspaces",
                  {"data": [{"type": "workspaces", "id": tf_workspace["id"]}]})
        var_set["workspaces"].add(tf_workspace["id"])
        return True

    def create_variable_set(self, organization, name, variables_set: List[Dict]):
        existing = self.find_variable_set(organization, name)
        if existing:
            scope = "global" if existing["attributes"].get("global") else \
                "not global, it is applied to each workspace a migration run needs it in"
            ConsoleOutput.info(f"Variable set '{name}' already exists ({scope})")
            return

        data = {
            "data": {
                "type": "varsets",
                "attributes": {
                    "name": name,
                    "global": True,
                    "priority": True,
                },
                "relationships": {
                    "vars": {
                        "data": variables_set
                    }
                }
            }
        }

        self.post(f"organizations/{organization}/varsets", data)

    def get_current_cv(self, tf_workspace: dict) -> Optional[str]:
        # Request several versions: TFC exposes a `download` link only while the configuration
        # archive is still available (uploaded and not yet garbage collected), so the most recent
        # configuration version is not necessarily downloadable.
        configuration_versions = self.get(
            f"workspaces/{tf_workspace['id']}/configuration-versions",
            {"page[size]": 10}
        )['data']
        if not len(configuration_versions):
            ConsoleOutput.warning("Configuration version is unavailable")
            return

        download_url = None
        for cv in configuration_versions:
            download_url = (cv.get("links") or {}).get("download")
            if download_url:
                break
            ConsoleOutput.info(
                f"Configuration version '{cv['id']}' (status '{cv['attributes'].get('status')}') "
                "cannot be downloaded, trying an older one"
            )

        if not download_url:
            ConsoleOutput.warning(
                "None of the recent configuration versions can be downloaded from TFC/E"
            )
            return

        output_dir = "./terraform-cloud"
        os.makedirs(output_dir, exist_ok=True)
        content = self.download_cv(download_url)  # must be bytes
        with open(os.path.join(output_dir, f"{tf_workspace['id']}.tar.gz"), "wb") as f:
            f.write(content)

        tar_path = os.path.join(output_dir, f"{tf_workspace['id']}.tar.gz")
        extract_dir = os.path.join(output_dir, tf_workspace['id'])  # e.g., ./terraform-cloud/<workspace-id>/

        os.makedirs(extract_dir, exist_ok=True)
        with tarfile.open(tar_path, "r:gz") as tar:
            tar.extractall(path=extract_dir, filter='fully_trusted')

        # TFC returns null for workspaces that run from the repository root.
        working_directory = normalize_working_directory(tf_workspace['attributes'].get('working-directory'))
        configuration_dir = os.path.join(extract_dir, *working_directory.split("/")) if working_directory \
            else extract_dir

        if not os.path.isdir(configuration_dir):
            ConsoleOutput.warning(
                f"Working directory '{working_directory}' does not exist in the downloaded configuration version"
            )
            return

        return configuration_dir


class ScalrClient(APIClient):
    def __init__(self, hostname: str, token: str):
        super().__init__(hostname, token, "/api/iacp/v3/")

    def raise_http_error(self, e: urllib.error.HTTPError) -> None:
        raise errors.ScalrAPIError(e)

    def init_backend_secrets(self, args: MigratorArgs):
        account_relationships = {
            "account": {
                "data": {
                    "type": "accounts",
                    "id": args.account_id
                }
            }
        }

        vars_to_create = {
            "SCALR_HOSTNAME": args.scalr_hostname,
            "SCALR_TOKEN": args.scalr_token,
            "TFE_HOSTNAME": args.tfc_hostname,
            "TFE_TOKEN": args.tfc_token,
        }

        for key in vars_to_create:
            vars_filters = {
                "filter[account]": args.account_id,
                "filter[key]": key,
                "filter[environment]": None
            }
            if self.get("vars", vars_filters)["data"]:
                continue
            try:
                self.create_variable(
                    key,
                    vars_to_create[key],
                    "shell",
                    True,
                    False,
                    "Created by migrator",
                    account_relationships
                )
            except errors.APIError as e:
                if e.code == 422:
                    ConsoleOutput.info(f"Variable '{key}' already exists")
                    continue

    def update_consumers(self, workspace_id, consumers: list[str]):
        relationships = []

        for consumer in consumers:
            relationships.append({
                "type": "workspaces",
                "id": consumer
            })

        self.patch(f"workspaces/{workspace_id}/relationships/remote-state-consumers", {"data": relationships})

    def update_workspace(self, workspace_id, payload: Dict):
        return self.patch(f"workspaces/{workspace_id}", payload)

    def get_environment(self, name: str) -> Optional[Dict]:
        try:
            response = self.get("environments", filters={"filter[name]": name})
            environments = response.get("data", [])

            return environments[0] if environments else None
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise errors.APIError(e)

    def get_workspace(self, environment_id, name: str) -> Optional[Dict]:
        try:
            response = self.get("workspaces", {"filter[name]": name, "filter[environment]": environment_id})
            workspaces = response.get("data", [])

            return workspaces[0] if workspaces else None
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise errors.APIError(e)

    def create_environment(self, name: str, account_id: str) -> Dict:
        data = {
            "data": {
                "type": "environments",
                "attributes": {
                    "name": name,
                },
                "relationships": {
                    "account": {
                        "data": {
                            "id": account_id,
                            "type": "accounts"
                        }
                    }
                }
            }
        }
        return self.post("environments", data)

    def create_workspace(
            self,
            env_id: str,
            attributes: Dict,
            vcs_id: Optional[str] = None,
            agent_pool_id: Optional[str] = None
    ) -> Dict:
        relationships = {
            "environment": {
                "data": {
                    "type": "environments",
                    "id": env_id,
                }
            }
        }

        if vcs_id:
            relationships["vcs-provider"] = {"data": {"type": "vcs-providers", "id": vcs_id}}
        if agent_pool_id:
            relationships["agent-pool"] = {"data": {"type": "agent-pools", "id": agent_pool_id}}

        filtered_attributes = {k: v for k, v in attributes.items() if v is not None}
        if "vcs-repo" in filtered_attributes and filtered_attributes["vcs-repo"]:
            filtered_attributes["vcs-repo"] = {
                k: v for k, v in filtered_attributes["vcs-repo"].items() if v is not None
            }

        data = {
            "data": {
                "type": "workspaces",
                "attributes": filtered_attributes,
                "relationships": relationships,
            }
        }

        if os.getenv("SCALR_DEBUG_ENABLED"):
            ConsoleOutput.debug(f"Creating workspace with payload: {json.dumps(data, indent=2)}")

        return self.post("workspaces", data)

    def link_provider_config(self, workspace_id: str, pc_id: str) -> Dict:
        data = {
            "data": {
                "type": "provider-configuration-links",
                "relationships": {
                    "provider-configuration": {
                        "data": {"id": pc_id, "type": "provider-configurations"}
                    }
                }
            }
        }

        return self.post(f"workspaces/{workspace_id}/provider-configuration-links", data)

    def get_provider_config_links(self, workspace_id: str) -> List[Dict]:
        links: List[Dict] = []
        page = 1
        while True:
            response = self.get(f"workspaces/{workspace_id}/provider-configuration-links",
                                {"page[size]": 100, "page[number]": page})
            links.extend(response.get("data", []))
            if not (response.get("meta") or {}).get("pagination", {}).get("next-page"):
                return links
            page += 1

    def get_provider_configurations(self, name: Optional[str] = None, page: int = 1) -> Dict:
        filters = {
            "page[size]": 100,
            "page[number]": page,
        }
        if name:
            filters["filter[name]"] = name
        return self.get("provider-configurations", filters)

    def create_provider_configuration(
            self,
            account_id: str,
            attributes: Dict,
            environment_ids: Optional[List[str]] = None,
    ) -> Dict:
        relationships = {
            "account": {
                "data": {
                    "type": "accounts",
                    "id": account_id,
                }
            }
        }

        if environment_ids:
            relationships["environments"] = {
                "data": [{"type": "environments", "id": env_id} for env_id in environment_ids]
            }

        data = {
            "data": {
                "type": "provider-configurations",
                "attributes": {k: v for k, v in attributes.items() if v is not None},
                "relationships": relationships,
            }
        }

        # Payloads are not logged even in debug mode: provider credentials are passed as attributes.
        return self.post("provider-configurations", data)

    def update_provider_configuration(self, pc_id: str, attributes: Dict) -> Dict:
        data = {
            "data": {
                "type": "provider-configurations",
                "id": pc_id,
                "attributes": {k: v for k, v in attributes.items() if v is not None},
            }
        }
        return self.patch(f"provider-configurations/{pc_id}", data)

    def create_provider_configuration_parameter(self, pc_id: str, attributes: Dict) -> Dict:
        data = {
            "data": {
                "type": "provider-configuration-parameters",
                "attributes": {k: v for k, v in attributes.items() if v is not None},
            }
        }
        return self.post(f"provider-configurations/{pc_id}/parameters", data)

    def create_state_version(self, workspace_id: str, attributes: Dict) -> Dict:
        data = {
            "data": {
                "type": "state-versions",
                "attributes": attributes,
                "relationships": {
                    "workspace": {
                        "data": {
                            "type": "workspaces",
                            "id": workspace_id
                        }
                    }
                }
            }
        }
        return self.post("state-versions", data)

    def create_variable(
            self,
            key: str,
            value: str,
            category: str,
            sensitive: bool,
            is_hcl: bool = False,
            description: Optional[str] = None,
            relationships: Optional[Dict] = None,
    ) -> Optional[Dict]:
        data = {
            "data": {
                "type": "vars",
                "attributes": {
                    "key": key,
                    "value": value,
                    "category": category,
                    "sensitive": sensitive,
                    "description": description,
                    "hcl": is_hcl,
                },
                "relationships": relationships or {}
            }
        }
        response = self.post("vars", data)

        return response

    def get_var_sets(self, name: Optional[str] = None, page: int = 1) -> Dict:
        filters = {
            "page[size]": 100,
            "page[number]": page,
        }
        if name:
            filters["filter[name]"] = name
        return self.get("var-sets", filters)

    def create_var_set(
            self,
            name: str,
            description: Optional[str] = None,
            is_shared: bool = False,
            environment_ids: Optional[List[str]] = None
    ) -> Dict:
        relationships = {}
        if environment_ids:
            relationships["environments"] = {
                "data": [{"type": "environments", "id": env_id} for env_id in environment_ids]
            }

        data = {
            "data": {
                "type": "var-sets",
                "attributes": {
                    "name": name,
                    "description": description,
                    "is-shared": is_shared,
                },
                "relationships": relationships,
            }
        }
        return self.post("var-sets", data)

    def update_var_set(
            self,
            var_set_id: str,
            name: str,
            description: Optional[str] = None,
            is_shared: bool = False,
            environment_ids: Optional[List[str]] = None
    ) -> Dict:
        relationships = {}
        if environment_ids is not None:
            relationships["environments"] = {
                "data": [{"type": "environments", "id": env_id} for env_id in environment_ids]
            }

        data = {
            "data": {
                "type": "var-sets",
                "id": var_set_id,
                "attributes": {
                    "name": name,
                    "description": description,
                    "is-shared": is_shared,
                },
                "relationships": relationships,
            }
        }
        return self.patch(f"var-sets/{var_set_id}", data)

    def get_var_set(self, var_set_id: str, filters: Optional[Dict] = None) -> Dict:
        return self.get(f"var-sets/{var_set_id}", filters or {})

    def create_var_set_variable(
            self,
            var_set_id: str,
            key: str,
            value: str,
            category: str,
            sensitive: bool,
            is_hcl: bool = False,
            description: Optional[str] = None,
    ) -> Dict:
        data = {
            "data": {
                "type": "var-set-variables",
                "attributes": {
                    "key": key,
                    "value": value,
                    "category": category,
                    "sensitive": sensitive,
                    "description": description,
                    "hcl": is_hcl,
                },
                "relationships": {
                    "var-set": {
                        "data": {
                            "type": "var-sets",
                            "id": var_set_id,
                        }
                    }
                }
            }
        }
        return self.post("var-set-variables", data)

    def get_var_set_variables(self, var_set_id: str, key: Optional[str] = None, category: Optional[str] = None,
                              page: int = 1) -> Dict:
        filters = {
            "filter[var-set]": var_set_id,
            "page[size]": 100,
            "page[number]": page,
        }
        if key:
            filters["filter[key]"] = key
        if category:
            filters["filter[category]"] = category
        return self.get("var-set-variables", filters)

    def add_workspace_variable_sets(self, workspace_id: str, var_set_ids: List[str]) -> Dict:
        data = {
            "data": [{"type": "var-sets", "id": var_set_id} for var_set_id in var_set_ids]
        }
        return self.post(f"workspaces/{workspace_id}/relationships/var-sets", data)

    def get_current_state(self, workspace_id: str) -> Optional[Dict]:
        try:
            return self.get(f"workspaces/{workspace_id}/current-state-version")
        except errors.APIError as e:
            if e.code != 404:
                raise e

    def get_workspace_by_id(self, workspace_id: str) -> Optional[Dict]:
        try:
            return self.get(f"workspaces/{workspace_id}")["data"]
        except errors.APIError as e:
            if e.code != 404:
                raise e

    def get_workspace_variables(self, workspace_id: str) -> List[Dict]:
        variables: List[Dict] = []
        page = 1
        while True:
            response = self.get("vars", {"filter[workspace]": workspace_id, "page[size]": 100, "page[number]": page})
            variables.extend(response.get("data", []))
            next_page = response.get("meta", {}).get("pagination", {}).get("next-page")
            if not next_page:
                return variables
            page = next_page

    def find_team(self, name: str) -> Optional[Dict]:
        teams = self.get("teams", {"filter[name]": name})["data"]
        return next((team for team in teams if team["attributes"]["name"] == name), None)

    def find_role(self, name: str) -> Optional[Dict]:
        roles = self.get("roles", {"filter[name]": name})["data"]
        return next((role for role in roles if role["attributes"]["name"] == name), None)

    def _get_by_id(self, route: str) -> Optional[Dict]:
        try:
            return self.get(route)["data"]
        except errors.APIError as e:
            if e.code != 404:
                raise e

    def get_team_by_id(self, team_id: str) -> Optional[Dict]:
        return self._get_by_id(f"teams/{team_id}")

    def get_role_by_id(self, role_id: str) -> Optional[Dict]:
        return self._get_by_id(f"roles/{role_id}")

    def get_ssh_key(self, ssh_key_id: str) -> Optional[Dict]:
        return self._get_by_id(f"ssh-keys/{ssh_key_id}")

    def link_ssh_key(self, workspace_id: str, ssh_key_id: str) -> Dict:
        # Not a JSON:API document: the endpoint takes a plain object.
        url = f"https://{self.hostname}{self.api_version}workspaces/{workspace_id}/ssh-key-links"
        headers = {**self.headers, "Content-Type": "application/json"}
        return self.make_request(url, method="POST", data={"ssh-key": ssh_key_id}, headers=headers)

    def list_access_policies(self, filters: Dict) -> List[Dict]:
        return self.get("access-policies", {**filters, "page[size]": 100})["data"]

    def create_access_policy(self, team_id: str, scope_type: str, scope_id: str, role_ids: List[str]) -> Dict:
        """`scope_type` is `workspaces` or `environments`."""
        relationship = "workspace" if scope_type == "workspaces" else "environment"
        data = {
            "data": {
                "type": "access-policies",
                "relationships": {
                    "team": {"data": {"type": "teams", "id": team_id}},
                    relationship: {"data": {"type": scope_type, "id": scope_id}},
                    "roles": {"data": [{"type": "roles", "id": role_id} for role_id in role_ids]},
                },
            }
        }
        return self.post("access-policies", data)

    def create_run_trigger(self, upstream_id: str, downstream_id: str) -> Dict:
        data = {
            "data": {
                "type": "run-triggers",
                "relationships": {
                    "upstream": {"data": {"type": "workspaces", "id": upstream_id}},
                    "downstream": {"data": {"type": "workspaces", "id": downstream_id}},
                },
            }
        }
        return self.post("run-triggers", data)

    def create_plan_only_run(self, workspace_id: str, message: str) -> Dict:
        data = {
            "data": {
                "type": "runs",
                "attributes": {"is-dry": True, "message": message},
                "relationships": {"workspace": {"data": {"type": "workspaces", "id": workspace_id}}},
            }
        }
        return self.post("runs", data)

    def get_run(self, run_id: str) -> Dict:
        return self.get(f"runs/{run_id}")["data"]

# FirecREST

FirecREST is a RESTful API for programmatically accessing High-Performance Computing resources, developed at CSCS.

Users can make use of FirecREST to automate access to HPC, enabling [CI/CD pipelines](<https://eth-cscs.github.io/firecrest-v2/use_cases/CI-pipeline/>), [workflow orchestrators](<https://eth-cscs.github.io/firecrest-v2/use_cases/workflow-orchestrator/>), and other tools against HPC resources.

Additionally, scientific platform developers can integrate FirecREST into [web-enabled portals](<https://eth-cscs.github.io/firecrest-ui/home/>) and [web UI applications](<https://eth-cscs.github.io/firecrest-v2/use_cases/UI-client-credentials/>), allowing them to securely access authenticated and authorized CSCS services such as job submission and data transfer on HPC systems.

Users can make HTTP requests to perform the following operations:

- basic system utilities like `ls`, `mkdir`, `mv`, `chmod`, `chown`, among others
- actions against the Slurm workload manager (submit, query, and cancel jobs of the user)
- internal (between CSCS systems) and external (to/from CSCS systems) data transfers

## FirecREST specification

[Version 2 of the FirecREST API](<https://eth-cscs.github.io/firecrest-v2>) is provided on Alps. See the following external documentation pages for more detailed information:

- [FirecREST-v2 documentation](<https://eth-cscs.github.io/firecrest-v2/user_guide/>): for detailed documentation.
- [FirecREST-v2 API specification](<https://eth-cscs.github.io/firecrest-v2/openapi>): for the full feature set.

> [!WARNING]
>
> **Version 1 deprecation**
>
> FirecREST version 1 was decommissioned on Alps on December 5th, 2025

## FirecREST Deployment on Alps

FirecREST is available for all three major [Alps platforms](<https://docs.cscs.ch/alps/platforms/index.md#platforms-on-alps> "Platforms on Alps"), with a dedicated API endpoint for each platform.

| Platform | API Endpoint | Clusters |
| --- | --- | --- |
| [HPC Platform](<https://docs.cscs.ch/platforms/hpcp/index.md#hpc-platform>) | https://api.cscs.ch/hpc/firecrest/v2 | [Daint](<https://docs.cscs.ch/clusters/daint/index.md#daint>), [Eiger](<https://docs.cscs.ch/clusters/eiger/index.md#eiger>) |
| [ML Platform](<https://docs.cscs.ch/platforms/mlp/index.md#machine-learning-platform> "Machine learning platform") | https://api.cscs.ch/ml/firecrest/v2 | [Bristen](<https://docs.cscs.ch/clusters/bristen/index.md#bristen>), [Clariden](<https://docs.cscs.ch/clusters/clariden/index.md#clariden>) |
| [C&amp;W Platform](<https://docs.cscs.ch/platforms/cwp/index.md#climate-and-weather-platform> "Climate and Weather Platform") | https://api.cscs.ch/cw/firecrest/v2 | [Santis](<https://docs.cscs.ch/clusters/santis/index.md#santis>) |
| [Beverin](<https://docs.cscs.ch/clusters/beverin/index.md#beverin>) | https://api.cscs.ch/beverin/firecrest/v2 | [Beverin](<https://docs.cscs.ch/clusters/beverin/index.md#beverin>) |
| MeteoSwiss (MCH) | https://api.cscs.ch/mch/firecrest/v2 | Balfrin, Linard |

## Accessing FirecREST

### Clients and access tokens

For authenticating requests to FirecREST, [client applications](<https://docs.cscs.ch/services/devportal/index.md#application> "Application") use an **access token** instead of directly using the user’s credentials. The access token is a signed JSON Web Token ([JWT](<https://jwt.io/introduction>)) which contains user information and is only valid for a short time (5 minutes). Behind the API, all commands launched by the client will use the account of the user that registered the client, inheriting their access rights.

Every client has a client ID (Consumer Key) and a secret (Consumer Secret) that are used to get a short-lived access token with an HTTP request.

> [!NOTE]
>
> **`curl` call to fetch the access token**
>
> ```text
> curl -s -X POST https://auth.cscs.ch/auth/realms/firecrest-clients/protocol/openid-connect/token \
>      --data "grant_type=client_credentials" \
>      --data "client_id=<client_id>" \
>      --data "client_secret=<client_secret>"
> ```

Clients are managed on the [CSCS Developer Portal](<https://docs.cscs.ch/services/devportal/index.md#developer-portal>). The Developer Portal guide explains how to [create a client](<https://docs.cscs.ch/services/devportal/index.md#creating-an-application> "Creating an application"), [generate its keys](<https://docs.cscs.ch/services/devportal/index.md#configuring-production-keys> "Configuring production keys"), [store the keys](<https://docs.cscs.ch/services/devportal/index.md#storing-your-keys> "Storing your keys") on your computer, and use them to [request an access token](<https://docs.cscs.ch/services/devportal/index.md#request-an-access-token> "Request an access token").

To use your client credentials to access FirecREST, follow the [API documentation](<https://eth-cscs.github.io/firecrest-v2/openapi>).

### Service Account API keys

[Service Accounts](<https://docs.cscs.ch/access/service-accounts/index.md#service-accounts>) provide programmatic, non-interactive access to CSCS resources. A Service Account API key can be used to authenticate requests to FirecREST instead of a personal client application. This is useful for automated workflows that need to call FirecREST but should not be tied to a personal user account or Developer Portal application.

> [!WARNING]
>
> **Experimental**
>
> Calling FirecREST with a Service Account API key is an experimental service. The endpoints and the authentication flow described in this section can change without a deprecation period.
>
> Service Accounts are not allowed to use these endpoints by default: each Service Account has to be explicitly allowlisted first. To request access, open a ticket at the [CSCS Service Desk](<https://support.cscs.ch>) stating the name of the Service Account and the project it belongs to.

> [!NOTE]
>
> **Requesting a Service Account**
>
> To use FirecREST with a Service Account you first need a Service Account and its API key. See [Requesting a Service Account](<https://docs.cscs.ch/accounts/account-create/index.md#requesting-a-service-account>) for how to create one.

Service Account requests are not sent to the [platform endpoints](<https://docs.cscs.ch/access/firecrest/index.md#firecrest-deployment-on-alps> "FirecREST Deployment on Alps"), but to a separate proxy deployment at `https://f7t-pat.api.svc.cscs.ch/<platform>`, where the platform path selects which FirecREST deployment the request is forwarded to.

| Platform | Service Account endpoint | Clusters |
| --- | --- | --- |
| [HPC Platform](<https://docs.cscs.ch/platforms/hpcp/index.md#hpc-platform>) | `https://f7t-pat.api.svc.cscs.ch/hpcp` | [Daint](<https://docs.cscs.ch/clusters/daint/index.md#daint>), [Eiger](<https://docs.cscs.ch/clusters/eiger/index.md#eiger>) |
| [ML Platform](<https://docs.cscs.ch/platforms/mlp/index.md#machine-learning-platform> "Machine learning platform") | `https://f7t-pat.api.svc.cscs.ch/mlp` | [Bristen](<https://docs.cscs.ch/clusters/bristen/index.md#bristen>), [Clariden](<https://docs.cscs.ch/clusters/clariden/index.md#clariden>) |
| [C&amp;W Platform](<https://docs.cscs.ch/platforms/cwp/index.md#climate-and-weather-platform> "Climate and Weather Platform") | `https://f7t-pat.api.svc.cscs.ch/cw` | [Santis](<https://docs.cscs.ch/clusters/santis/index.md#santis>) |

The API surface under each endpoint is the same as the corresponding platform deployment. The API key is passed in the `X-API-Key` header, and unlike the platform endpoints, the proxy does not require an OAuth2 access token.

List FirecREST systems using a Service Account

```bash
curl -s -X GET "https://f7t-pat.api.svc.cscs.ch/hpcp/status/systems" \
     -H "X-API-Key: $CSCS_API_KEY"
```

For calling the proxy from Python, see [using a Service Account with pyFirecREST](<https://docs.cscs.ch/access/firecrest/index.md#using-a-service-account-api-key> "Using a Service Account API key").

> [!WARNING]
>
> **Keep your API key secret**
>
> The Service Account API key is a credential. Store it in a secret manager or CI/CD variable and never commit it to a repository.

## Getting Started

### Using the Python Interface

One way to get started is by using [pyFirecREST](<https://pyfirecrest.readthedocs.io/>), a Python package with a collection of wrappers for the different functionalities of FirecREST. This package simplifies the usage of FirecREST by making multiple requests in the background for more complex workflows as well as by refreshing the access token before it expires.

> [!NOTE]
>
> **Try FirecREST using pyFirecREST v2**
>
> ```python
> import json
> import firecrest as f7t
>
> client_id = "<client_id>"
> client_secret = "<client_secret>"
> token_uri = "https://auth.cscs.ch/auth/realms/firecrest-clients/protocol/openid-connect/token"
>
> # Setup the client for the specific account
> # For instance, for the Alps HPC Platform system Daint:
>
> client = f7t.v2.Firecrest(
>     firecrest_url="https://api.cscs.ch/hpc/firecrest/v2",
>     authorization=f7t.ClientCredentialsAuth(client_id, client_secret, token_uri)
> )
>
> # Status of the systems, filesystems and schedulers:
> print(json.dumps(client.systems(), indent=2))
>
> # Output: information about systems and health status of the infrastructure
> # [
> #   {
> #     "name": "daint",
> #     "ssh": {                           # --> SSH settings
> #       "host": "daint.alps.cscs.ch",
> #       "port": 22,
> #       "maxClients": 100,
> #       "timeout": {
> #         "connection": 5,
> #         "login": 5,
> #         "commandExecution": 5,
> #         "idleTimeout": 60,
> #         "keepAlive": 5
> #       }
> #     },
> #     "scheduler": {                     # --> Scheduler settings
> #       "type": "slurm",
> #       "version": "24.05.4",
> #       "apiUrl": null,
> #       "apiVersion": null,
> #       "timeout": 10
> #     },
> #     "servicesHealth": [                # --> Health status of services
> #       {
> #         "serviceType": "scheduler",
> #         "lastChecked": "2025-03-18T23:34:51.167545Z",
> #         "latency": 0.4725925922393799,
> #         "healthy": true,
> #         "message": null,
> #         "nodes": {
> #           "available": 21,
> #           "total": 858
> #         }
> #       },
> #       {
> #         "serviceType": "ssh",
> #         "lastChecked": "2025-03-18T23:34:52.054056Z",
> #         "latency": 1.358715295791626,
> #         "healthy": true,
> #         "message": null
> #       },
> #       {
> #         "serviceType": "filesystem",
> #         "lastChecked": "2025-03-18T23:34:51.969350Z",
> #         "latency": 1.2738196849822998,
> #         "healthy": true,
> #         "message": null,
> #         "path": "/capstor/scratch/cscs"
> #       },
> #     (...)
> #     "fileSystems": [                   # --> Filesystem settings
> #       {
> #         "path": "/capstor/scratch/cscs",
> #         "dataType": "scratch",
> #         "defaultWorkDir": true
> #       },
> #       {
> #         "path": "/users",
> #         "dataType": "users",
> #         "defaultWorkDir": false
> #       },
> #       {
> #         "path": "/capstor/store/cscs",
> #         "dataType": "store",
> #         "defaultWorkDir": false
> #       }
> #     ]    
> #   }
> # ]
>
> # List content of directories
> print(json.dumps(client.list_files("daint", "/capstor/scratch/cscs/<username>"),
>                                 indent=2))
>
> # [
> #   {
> #     "name": "directory",
> #     "type": "d",
> #     "linkTarget": null,
> #     "user": "<username>",
> #     "group": "<project>",
> #     "permissions": "rwxr-x---+",
> #     "lastModified": "2024-09-02T12:34:45",
> #     "size": "4096"
> #   },
> #   {
> #     "name": "file.txt",
> #     "type": "-",
> #     "linkTarget": null,
> #     "user": "<username>",
> #     "group": "<project>",
> #     "permissions": "rw-r-----+",
> #     "lastModified": "2024-09-02T08:26:04",
> #     "size": "131225"
> #   }
> # ]
> ```

The tutorial is written for a generic instance of FirecREST but if you have a valid user at CSCS you can test it directly with your resource allocation on the exposed systems.

#### Using a Service Account API key

pyFirecREST supports the `X-API-Key` authentication used by the [Service Account endpoints](<https://docs.cscs.ch/access/firecrest/index.md#service-account-api-keys> "Service Account API keys") through the `ApiKeyAuth` authorization class, available from pyFirecREST version 3.10.0. Pass an `ApiKeyAuth` object instead of `ClientCredentialsAuth` when creating the client, and point the client at the Service Account endpoint of your platform. The rest of the client API is the same as with a personal client application.

> [!NOTE]
>
> **Use a Service Account API key with pyFirecREST**
>
> The examples read the API key from the `CSCS_API_KEY` environment variable and inspect systems, user information and files on the HPC Platform.
>
> ```python
> import json
> import os
>
> import firecrest as f7t
>
> client = f7t.v2.Firecrest(
>     firecrest_url="https://f7t-pat.api.svc.cscs.ch/hpcp",
>     authorization=f7t.ApiKeyAuth(os.environ["CSCS_API_KEY"]),
> )
>
> system = "daint"
>
> print("Systems:")
> for s in client.systems():
>     print(f"  - {s['name']}")
>
> print("\nUser info:")
> user = client.userinfo(system_name=system)
> print(json.dumps(user, indent=2))
>
> print("\nHome directory:")
> username = user["user"]["name"]
> for entry in client.list_files(system_name=system, path=f"/users/{username}"):
>     print(f"  {entry.get('permissions', ''):>10}  {entry.get('name')}")
> ```
>
> The `firecrest` command line tool shipped with pyFirecREST reads the API key from the `FIRECREST_API_KEY` environment variable, or from the `--api-key` option.
>
> Query FirecREST with a Service Account API key
>
> ```console
> $ export FIRECREST_URL=https://f7t-pat.api.svc.cscs.ch/hpcp
> $ export FIRECREST_API_KEY=$CSCS_API_KEY
> $ firecrest systems
> $ firecrest ls --system daint /users/<username>
> ```

### Data transfer with FirecREST

In addition to the [external transfer methods at CSCS](<https://docs.cscs.ch/storage/transfer/index.md#external-transfer> "External Transfer"), FirecREST provides automated data transfer within the API.

A staging area is used for external transfers and downloading/uploading a file from/to a CSCS filesystem.

> [!NOTE]
>
> pyFirecREST hides this complexity to the user. We strongly recommend to use this library for these tasks.

#### Examples of data transfer via pyFirecREST

> [!NOTE]
>
> **Upload a large file using FirecREST-v2**
>
> ```python
> import firecrest as f7t
>
> (...)
>
> system = "daint"
> source_path = "/path/to/local/file"
> target_dir = "/capstor/scratch/cscs/<username>"
> target_file = "file"
> account = "<project>"
>
>
> upload_task = client.upload(system,
>                             local_file=source_path,
>                             directory=target_dir,
>                             filename=target_file,
>                             account=account,
>                             blocking=True)    
> ```

> [!NOTE]
>
> **Download a large file using FirecREST-v2**
>
> ```python
> import firecrest as f7t
>
> (...)
>
> system = "daint"
> source_path = "/capstor/scratch/cscs/<username>/file"
> target_path = "/path/to/local/file"
> account = "<project>"
>
>
> download_task = client.download(system,
>                                 source_path=source_path,
>                                 target_path=target_path,
>                                 account=account,
>                                 blocking=True)
> ```

> [!NOTE]
>
> **Job submission through FirecREST**
>
> FirecREST provides an abstraction for job submission using in the backend the Slurm scheduler of the vCluster.
>
> When submitting a job via the different [endpoints](<https://firecrest.readthedocs.io/en/latest/reference.html#compute>), you should pass the `-l` option to the `/bin/bash` command on the batch file.
>
> ```bash
> #!/bin/bash -l
>
> #SBATCH --nodes=1
> ...
> ```
>
> This option ensures that the job submitted uses the same environment as your login shell to access the system-wide profile (`/etc/profile`) or to your profile (in files like `~/.bash_profile`, `~/.bash_login`, or `~/.profile`).

### MCP server

AI agents and coding assistants (such as Claude Desktop) can be connected to CSCS HPC systems using the **Model Context Protocol (MCP)**. The [firecrest-agent-tools](<https://github.com/eth-cscs/firecrest-agent-tools>) repository provides a Docker Compose configuration to run a local MCP server built on PyFirecREST and FastMCP.

> [!NOTE]
>
> **MCP server in an early-stage implementation**
>
> The MCP server is currently an early-stage implementation. AI agents may submit jobs or perform operations that consume computational resources and user allocations. Always review agent-proposed actions before execution and monitor your allocation usage. We are working on improving the server with additional safeguards and resource-management mechanisms.

To launch the server locally you can clone the repository, navigate to the `firecrest-mcp` directory:

```bash
git clone https://github.com/eth-cscs/firecrest-agent-tools.git
cd firecrest-agent-tools/firecrest-mcp
```

and create a `.env` file with your client credentials and target FirecREST server URL:

```bash
OAUTH_CLIENT_ID=<your-client-id>
OAUTH_CLIENT_SECRET=<your-client-secret>
OAUTH_TOKEN_URL=https://cscs.ch
OAUTH_SCOPES="firecrest-v2"
BACKEND_API_BASE_URL=<FirecREST URL>
```

Alternatively, you can configure your CSCS API credentials by providing your agent with the [`cscs-api-keys` skill](<https://github.com/eth-cscs/cscs-docs/blob/main/skills/cscs-api-keys/SKILL.md>). It will guide you through generating and securely storing your API keys, and verifying them. The MCP server can then use these credentials to authenticate requests to CSCS APIs.

Start the server:

```bash
docker compose up
```

The server can be stopped by interrupting it with `Ctrl+C` and:

```bash
docker compose down
```

With the local server running, you can connect it to popular MCP-compatible tools such as Claude Desktop or OpenCode. In both cases, you simply need to add the MCP server to the client’s configuration file.

The Claude Desktop configuration file is located at `~/.config/Claude/claude_desktop_config.json` in Linux and `~/Library/Application Support/Claude/claude_desktop_config.json` in MacOS. Add the firecrest server entry under the top-level mcpServers object:

```json
{
  "mcpServers": {
    "firecrest": {
      "command": "npx",
      "args": [
        "-y",
        "mcp-remote",
        "http://localhost:8888/mcp"
      ]
    }
  }
}
```

Save the file and restart Claude Desktop to load the MCP server connection.

To Verify the setup, open *Settings* in Claude Desktop and search for `firecrest` in the search bar. The `firecrest` MCP server should now appear in the list.

For OpenCode, add the following entry to the top-level mcp object in your configuration file:

```json
{
  "mcp": {
    "firecrest": {
      "type": "remote",
      "url": "http://localhost:8888/mcp",
      "enabled": true
    }
  }
}
```

Once the configuration has been saved, OpenCode should automatically detect the server. You can verify the connection by checking the MCP server list. The firecrest server should appear with the status Connected, indicated by a green dot.

## Further Information

- [HPC Console](<https://console.hpcp.cscs.ch>)
- [ML Console](<https://console.mlp.cscs.ch>)
- [C&amp;W Console](<https://console.cwp.cscs.ch>)
- [FirecREST OpenAPI Specification](<https://eth-cscs.github.io/firecrest-v2/openapi>)
- [FirecREST Official Docs](<https://eth-cscs.github.io/firecrest-v2>)
- [Documentation of pyFirecREST](<https://pyfirecrest.readthedocs.io/>)
- [FirecREST repository](<https://github.com/eth-cscs/firecrest-v2>)
- [What are JSON Web Tokens](<https://jwt.io/introduction>)
- [Python Requests](<https://requests.readthedocs.io/en/master/user/quickstart>)
- [Python Async API Calls](<https://docs.aiohttp.org/en/stable/>)
- [Using coding agents on Alps](<https://docs.cscs.ch/guides/coding-agents/>)

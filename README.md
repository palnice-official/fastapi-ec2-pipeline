# fastapi-ec2-pipeline

[![Test and deploy](https://github.com/palnice-official/fastapi-ec2-pipeline/actions/workflows/deploy.yml/badge.svg)](https://github.com/palnice-official/fastapi-ec2-pipeline/actions/workflows/deploy.yml)

A small FastAPI app that deploys itself to AWS. Every push to `main` runs the
tests, builds a Docker image, pushes it to Amazon ECR, deploys it with Amazon ECS
to an EC2 instance, and then proves that the new commit is live and healthy.

The app is tiny on purpose. The pipeline is the project.

| Route | Returns |
|---|---|
| `GET /` | service name and running version |
| `GET /health` | `{"status": "ok", "version": "<commit SHA>"}` |
| `GET /greet/{name}` | a greeting |

**Stack:** Python 3.12, FastAPI, pytest, Docker, GitHub Actions, AWS IAM (OIDC),
ECR, ECS on EC2, CloudWatch Logs.

## Architecture

```mermaid
flowchart LR
    dev["Developer"] -->|"git push main"| tests

    subgraph github["GitHub Actions"]
        tests["Test job: pytest"] -->|"pass"| deploy["Deploy job"]
    end

    subgraph aws["AWS ap-south-1"]
        iam["IAM deploy role"]
        ecr["ECR repository"]
        ecs["ECS service"]
        logs["CloudWatch Logs"]
        subgraph ec2["EC2 t3.micro"]
            app["FastAPI container"]
        end
    end

    deploy -->|"1. OIDC token"| iam
    deploy -->|"2. push image"| ecr
    deploy -->|"3. new task definition"| ecs
    ecs -->|"starts container"| app
    ecr -->|"image pull"| app
    app --> logs
    deploy -->|"4. GET /health"| app
    user["User"] -->|"HTTP port 80"| app
```

## How the pipeline works

The workflow is [.github/workflows/deploy.yml](.github/workflows/deploy.yml).

1. **Test.** Installs the pinned dependencies and runs pytest. If a test fails, the
   deploy job never starts.
2. **Authenticate.** The deploy job asks GitHub for a signed OIDC token and swaps it
   for temporary AWS credentials. No AWS access keys are stored anywhere.
3. **Build and push.** Builds the image with the commit SHA inside it and as its tag,
   then pushes it to ECR. A re-run of the same commit reuses the existing image.
4. **Deploy.** Registers a new ECS task definition for that image, updates the
   service, and waits until ECS reports it stable.
5. **Verify.** Calls `/health` and passes only if the status is `ok` **and** the
   version is this exact commit. If not, the run fails and prints the ECS events.

Step 5 checks the version because a failed ECS deploy rolls back to the old
container. That container is healthy too, so a plain `200 OK` would hide the failure.

## Design decisions

| Decision | Reason |
|---|---|
| OIDC instead of access keys | No long-lived secret to leak or rotate |
| Trust policy pinned to one repository, its IDs and `main` | No other repository or branch can use the role |
| Deploy role limited to one ECR repository, one task family and one service | A compromised pipeline can do little damage |
| Immutable image tags named by commit SHA | The running version is always known |
| Actions pinned to commit SHAs | A moved tag cannot change what runs |
| No SSH, only port 80 open | ECS handles deploys, so nobody logs in to the server |
| Container runs as a non-root user | Limits the impact of an app vulnerability |
| No load balancer | Saves cost, see the limits below |

## Known limits

- **Short downtime on each deploy.** There is one instance and one port 80, so the
  old container stops before the new one starts. A load balancer with dynamic ports
  would fix this.
- **HTTP only.** HTTPS needs a domain and a certificate.
- **The public IP changes** when the instance is stopped and started, and the
  `APP_URL` variable in GitHub must then be updated.
- **One instance in one zone.** If it fails, the app is down.

## Run it locally

With Python 3.12, in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python -m pytest -v
.\.venv\Scripts\python -m uvicorn app.main:app --reload
```

On Linux or macOS use `.venv/bin/python` instead.

With Docker:

```bash
docker build --build-arg APP_VERSION=local -t fastapi-ec2-pipeline:local .
docker run --rm -p 8000:8000 fastapi-ec2-pipeline:local
```

Then open http://127.0.0.1:8000/health.

## Deploy your own

Follow [docs/aws-setup.md](docs/aws-setup.md). It creates every AWS resource with
AWS CLI commands and explains the two values to store in GitHub.

## Cost

Approximate prices for Mumbai (`ap-south-1`), running all month, before tax, checked
in December 2026:

| Resource | Per month |
|---|---|
| EC2 `t3.micro` | $8.18 |
| Public IPv4 address | $3.65 |
| 30 GB gp3 disk | $2.74 |
| ECR, at most 5 images | about $0.03 |
| ECS on EC2, IAM, OIDC | $0 |
| **Total** | **about $14.60** |

New AWS accounts can cover this with Free Tier credits while they last. Stopping the
instance leaves only the disk and ECR, about $2.77.

## Tear it down

Follow [docs/teardown.md](docs/teardown.md) to delete everything and stop all
charges. It removes resources in dependency order:

1. ECS service, then the EC2 instance with its disk and public IP
2. ECS cluster and task definitions
3. ECR images, log group and security group
4. IAM roles and the GitHub OIDC provider

It ends with a check that lists anything left behind.

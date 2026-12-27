# Production Model Gateway

OpenAI-compatible FastAPI gateway with semantic caching, cost-aware provider routing, provider fallback, retries, and circuit breakers.

The original project brief describes a lightweight FastAPI/C++ multi-backend gateway with prefix-aware routing, strict token/cost budgets, and deterministic failover. The current codebase is a Python/FastAPI prototype: it implements semantic response caching, estimated-cost provider ordering, language-based provider preference, retries, and circuit-breaker fallback. It does not yet implement a C++ component, prefix-aware routing, or strict token/cost budgets.

## Run

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[test]"
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
```

## API

- `GET /health`
- `GET /metrics`
- `POST /v1/chat/completions`

Example:

```bash
curl -X POST http://localhost:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"gateway-default","messages":[{"role":"user","content":"Explain caching"}]}'
```

## Providers

Set `GATEWAY_PROVIDERS` to a comma-separated fallback chain. HTTP providers require a matching URL and optionally an API key:

```bash
GATEWAY_PROVIDERS=primary,fallback
GATEWAY_PROVIDER_PRIMARY_URL=https://api.example.com/v1/chat/completions
GATEWAY_PROVIDER_PRIMARY_API_KEY=...
GATEWAY_PROVIDER_FALLBACK_URL=https://backup.example.com/v1/chat/completions
GATEWAY_PROVIDER_FALLBACK_API_KEY=...
```

An HTTP provider must accept and return OpenAI-compatible chat completion JSON. The default `mock` provider is for local development and tests.

## Language-aware routing

The gateway detects common languages locally from writing system and frequent words, without sending text to an external detector. Configure preferred providers per detected language; other providers remain fallback candidates and are ordered by estimated cost:

```bash
GATEWAY_PROVIDERS=primary,spanish,japanese,budget
GATEWAY_LANGUAGE_ROUTES=es:spanish,primary;ja:japanese,primary
```

Routes use ISO 639-1 codes (for example `es`, `ja`, `fr`). Uncertain or unsupported detection returns `und` and uses normal cost-aware routing. Language routing metadata is returned under `gateway.language`. Detection is intentionally lightweight; validate it against your traffic before relying on it for strict localization requirements.

## AWS ECS Fargate

The CloudFormation templates in `infra/ecr.yaml` and `infra/ecs-fargate.yaml` create an ECR repository, internal ALB, and Fargate service. ECS requires an existing VPC and at least two public subnets across Availability Zones; task security groups accept traffic only from the internal load balancer. Fargate tasks receive public IPs for outbound image/provider access, but no inbound rule permits direct access. This avoids NAT gateway charges; use private subnets with controlled egress if your network policy requires them.

Deploy the ECR stack, build and push the image, then deploy ECS with the image URI, VPC ID/CIDR, and subnet IDs:

```bash
aws cloudformation deploy --template-file infra/ecr.yaml --stack-name model-gateway-ecr
ECR_URI=$(aws cloudformation describe-stacks --stack-name model-gateway-ecr \
  --query 'Stacks[0].Outputs[?OutputKey==`RepositoryUri`].OutputValue' --output text)
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
REGION=$(aws configure get region)
aws ecr get-login-password --region "$REGION" \
  | docker login --username AWS --password-stdin "$ACCOUNT_ID.dkr.ecr.$REGION.amazonaws.com"
docker build -t "$ECR_URI:initial" .
docker push "$ECR_URI:initial"

aws cloudformation deploy --template-file infra/ecs-fargate.yaml \
  --stack-name model-gateway \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides ImageUri="$ECR_URI:initial" \
    VpcId=vpc-abc123 VpcCidr=10.0.0.0/16 \
    SubnetIds=subnet-abc123,subnet-def456
```

Provider API keys belong in AWS Secrets Manager; pass their secret ARNs as stack parameters. The stack creates a separate random gateway bearer token and injects it into the service. Retrieve that token only from an authorized AWS identity:

```bash
aws secretsmanager get-secret-value \
  --secret-id <GatewayApiKeySecretArn> \
  --query SecretString --output text
```

The ALB DNS name is private and can only be reached from inside the VPC. Configure provider names/URLs, optional API-key secret ARNs, language routes, and per-provider token prices with the CloudFormation parameters. The mock provider is the default; set a real provider before sending production traffic.

## Vercel

The project includes a Vercel Python function entrypoint and rewrite configuration. Deploy from the project directory using the Vercel CLI:

```bash
npx vercel
```

Configure `GATEWAY_PROVIDERS` and each provider's URL/API key as Vercel environment variables before directing production traffic. Set `GATEWAY_REQUIRE_API_KEY=true` and `GATEWAY_API_KEY` for bearer protection. Vercel serverless instances are ephemeral: this in-memory semantic cache is per instance and is not shared or durable. Use a shared external cache to retain cache hits across instances and deployments.


To enable cost-aware routing, configure both input and output prices for each provider in USD per 1M tokens:

```bash
GATEWAY_PROVIDER_PRIMARY_INPUT_COST_PER_1M=0.15
GATEWAY_PROVIDER_PRIMARY_OUTPUT_COST_PER_1M=0.60
GATEWAY_PROVIDER_FALLBACK_INPUT_COST_PER_1M=0.05
GATEWAY_PROVIDER_FALLBACK_OUTPUT_COST_PER_1M=0.20
```

When all providers have prices, each request is routed to the lowest estimated cost first (prompt tokens are estimated from input length and output uses `max_tokens`, or 512 when omitted). Unpriced providers retain their configured fallback order and are attempted after priced providers. Cache matching is scoped by model, temperature, and output-token limit so similar prompts cannot reuse completions generated under different settings.

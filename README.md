# FaultLine

FaultLine is an AI-powered architecture copilot that analyzes distributed systems, identifies resilience risks, simulates failures, and helps engineering teams design more reliable software before it reaches production.

## Status

Early prototype. The current scanner targets **Java / Spring Boot** codebases and looks for outbound service calls (REST/gRPC clients, `WebClient`, `RestClient`, discovery clients, etc.) that have no circuit breaker, timeout, or fallback protection. It combines:

- **Java analysis** (`tree-sitter`) — detects Resilience4j-style protection: `@CircuitBreaker`/`@Retry`/etc. annotations, and the imperative `CircuitBreakerFactory.create(...).run(...)` pattern.
- **YAML analysis** — extracts `CircuitBreaker`/`Retry`/etc. filters declared in Spring Cloud Gateway `application.yml` config.
- Both are combined into a single report: a plain-language terminal summary, or an HTML dashboard.

Files under `src/test/**` are scanned but excluded from findings (test code calling a mock isn't a production risk).

## Requirements

- Python 3.12+
- A JDK (17+) if you also want to build/run the Java codebase being analyzed — not required just to run the scanner itself.

## Install

```
python -m venv .venv
.venv/Scripts/pip install -e .
```

## Usage

```
faultline <path-to-repo>
faultline <path-to-repo> --html report.html
```

Example, against the bundled reference target ([spring-petclinic-microservices](https://github.com/spring-petclinic/spring-petclinic-microservices)):

```
faultline references/spring-petclinic-microservices --html report.html
```

## Roadmap

- Broaden Java detection beyond the single-module case to a full multi-service dependency graph.
- Add an LLM reasoning layer on top of the extracted graph to classify risk severity, explain blast radius, and suggest fixes.
- Static failure-propagation simulation ("if service X goes down, what breaks?").
- Support additional languages/frameworks beyond Java + Spring.

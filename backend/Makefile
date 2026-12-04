DEER_FLOW_HOME ?= $(CURDIR)/.deer-flow
DEER_FLOW_HOME := $(abspath $(DEER_FLOW_HOME))
BACKEND_SANDBOX_HOME := $(abspath $(CURDIR)/sandbox)

install:
	uv sync --locked

dev:
	mkdir -p "$(DEER_FLOW_HOME)" "$(BACKEND_SANDBOX_HOME)"
	PYTHONPATH=. PYTHONIOENCODING=utf-8 PYTHONUTF8=1 DEER_FLOW_HOME="$(DEER_FLOW_HOME)" uv run --locked uvicorn app.gateway.app:app --host 127.0.0.1 --port 8001 \
		--reload \
		--reload-include='*.yaml' \
		--reload-include='.env' \
		--reload-exclude='*.pyc' \
		--reload-exclude='__pycache__' \
		--reload-exclude="$(BACKEND_SANDBOX_HOME)" \
		--reload-exclude="$(DEER_FLOW_HOME)"

gateway:
	PYTHONPATH=. PYTHONIOENCODING=utf-8 PYTHONUTF8=1 uv run --locked uvicorn app.gateway.app:app --host 127.0.0.1 --port 8001

# EAI-CUSTOM (geo-batch-cli P4): 空 DEER_FLOW_*/OPENAI_API_KEY 前缀 = 屏蔽仓库根 .env（容器部署
# env 文件）经模块级 load_dotenv(override=False) 毒入 host 测试进程；与 tests/conftest.py
# 中和块双保险。VAR= 空值经 sh 前缀赋值传给 uv，override=False 视空串为已存在键即不再覆盖。
# 2026-10-14: 上游分片版 test（fan-out）与本地直跑版并存——本目标改名 test-local，
# `test` 名让给上游分片入口（CI 直调 test-shard，不受影响）。
test-local:
	PYTHONPATH=. PYTHONIOENCODING=utf-8 PYTHONUTF8=1 DEER_FLOW_DEV_MODE= DEER_FLOW_HOME= DEER_FLOW_CONFIG_PATH= DEER_FLOW_EXTENSIONS_CONFIG_PATH= DEER_FLOW_DOCKER_SOCKET= DEER_FLOW_REPO_ROOT= DEER_FLOW_HOST_BASE_DIR= DEER_FLOW_HOST_SKILLS_PATH= OPENAI_API_KEY= uv run pytest -m "not live" --ignore=tests/blocking_io tests/ -v

# Run all six duration-balanced shards locally (matching CI); wait for every shard on failure.
TEST_JOBS ?= 6
TEST_SHARD_TARGETS := test-shard-1 test-shard-2 test-shard-3 test-shard-4 test-shard-5 test-shard-6
.PHONY: test test-shard test-bundled-extensions test-benchmark $(TEST_SHARD_TARGETS)
test:
	$(MAKE) --no-print-directory -k -j$(TEST_JOBS) $(TEST_SHARD_TARGETS)

$(TEST_SHARD_TARGETS):
	$(MAKE) --no-print-directory test-shard SPLITS=6 GROUP=$(patsubst test-shard-%,%,$@)

test-live:
	DEER_FLOW_RUN_LIVE_TESTS=1 PYTHONPATH=. PYTHONIOENCODING=utf-8 PYTHONUTF8=1 uv run pytest -m live tests/ -v -s

test-blocking-io:
	PYTHONPATH=. PYTHONIOENCODING=utf-8 PYTHONUTF8=1 uv run pytest tests/blocking_io -q --tb=short

# bid-review 注入集评测门禁(Task 20;设计文档 §7:分钟级,不进默认测试链/CI 手动触发,
# 任一门禁失败退出码 1)。指标单测(test_bid_review_metrics.py)归 make test 默认链;
# env 中和前缀与 test-local 同款(屏蔽仓库根 .env 毒入)。
.PHONY: eval-bid-review
eval-bid-review:
	PYTHONPATH=. PYTHONIOENCODING=utf-8 PYTHONUTF8=1 DEER_FLOW_DEV_MODE= DEER_FLOW_HOME= DEER_FLOW_CONFIG_PATH= DEER_FLOW_EXTENSIONS_CONFIG_PATH= DEER_FLOW_DOCKER_SOCKET= DEER_FLOW_REPO_ROOT= DEER_FLOW_HOST_BASE_DIR= DEER_FLOW_HOST_SKILLS_PATH= OPENAI_API_KEY= uv run python tests/eval/bid_review/run_eval.py

# Run the backend unit-test suite as one shard of a parallel CI split.
#   SPLITS = total number of shards; GROUP = 1-based shard index.
# Duration-aware: `least_duration` balances the shards by real wall-clock cost
# read from .test_durations. Shards only READ that file (no --store-durations),
# so concurrent CI jobs cannot race writes on it. Refresh it with
# `make test-shard-durations` after a meaningful change to the test set.
# `make test-shard SPLITS=6 GROUP=2` runs shard 2 of 6; a bare `make test-shard`
# runs the whole offline suite as a single split; `make test` runs all six shards.
SPLITS ?= 1
GROUP ?= 1
DURATIONS_FILE ?= .test_durations
test-shard:
	@test -f "$(DURATIONS_FILE)" || \
		(echo "error: $(DURATIONS_FILE) is missing; run 'make test-shard-durations' to regenerate the duration baseline" >&2; exit 1)
	PYTHONPATH=. PYTHONIOENCODING=utf-8 PYTHONUTF8=1 uv run pytest -m "not live and not bundled_extension and not benchmark" --ignore=tests/blocking_io --splits $(SPLITS) --group $(GROUP) --splitting-algorithm least_duration --durations-path=$(DURATIONS_FILE) tests/ -q

# Regenerate .test_durations from the offline core suite (non-live,
# non-blocking-I/O, non-bundled-extension, non-benchmark) so duration-aware
# sharding reflects real wall-clock cost. Run locally or in a periodic job, then
# commit the refreshed file.
test-shard-durations:
	PYTHONPATH=. PYTHONIOENCODING=utf-8 PYTHONUTF8=1 uv run pytest -m "not live and not bundled_extension and not benchmark" --ignore=tests/blocking_io --store-durations --clean-durations --durations-path=$(DURATIONS_FILE) tests/ -q

# Bundled extension examples own their behavior suites; the core shards exclude
# them so an optional example cannot fail an unrelated core PR. The extension CI
# workflow runs this target when an example, the extension contract or the
# bundled tests themselves change.
test-bundled-extensions:
	PYTHONPATH=. PYTHONIOENCODING=utf-8 PYTHONUTF8=1 uv run pytest -m "bundled_extension and not live" tests/ -q

# Offline benchmark script suites carry the `benchmark` marker; the core shards
# exclude them so benchmark harness scripts do not slow down unrelated core PRs.
# The benchmark CI workflow runs this target when benchmark scripts or tests change.
test-benchmark:
	PYTHONPATH=. PYTHONIOENCODING=utf-8 PYTHONUTF8=1 uv run pytest -m "benchmark and not live" tests/ -q

lint:
	uv run ruff check .
	uv run ruff format --check .

# EAI-CUSTOM(2026-09-17 OntoStudio S1): lint-ontology target 已随 ontology 域迁出——
# 脚本现居 ontostudio/backend/scripts/ontology_lint.py（独立服务自管 lint 职责）。

format:
	uv run ruff check . --fix && uv run ruff format .

detect-blocking-io:
	@PYTHONPATH=. PYTHONIOENCODING=utf-8 PYTHONUTF8=1 uv run python ../scripts/detect_blocking_io_static.py --output ../.deer-flow/blocking-io-findings.json

# Generate a new alembic revision by autogenerating the diff against the live
# ORM models. Usage: make migrate-rev MSG="add foo column to runs"
# The Gateway runs `alembic upgrade head` automatically at startup via
# `bootstrap_schema`, so there is intentionally no `migrate` / `migrate-stamp`
# target -- the single execution path keeps ops mistakes off the table.
# The script builds a fresh temp SQLite at head, then diffs the live models
# against it, so a clean checkout does NOT need a pre-existing ./data/deerflow.db.
migrate-rev:
	@if [ -z "$(MSG)" ]; then echo 'usage: make migrate-rev MSG="describe the change"'; exit 1; fi
	PYTHONPATH=. PYTHONIOENCODING=utf-8 PYTHONUTF8=1 uv run python scripts/_autogen_revision.py "$(MSG)"

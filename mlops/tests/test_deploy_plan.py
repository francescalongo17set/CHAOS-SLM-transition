from mlops.deploy_plan import plan

NOTHING = {"router": False, "embedder": False, "writer": False, "backend": False, "ui": False}


def deployed(changed, env_diff=""):
    return {app for app, yes in plan(changed, env_diff).items() if yes}


def test_each_app_redeploys_only_for_its_own_files():
    assert deployed(["mlops/serve_modal.py"]) == {"writer"}
    assert deployed(["ui/navisio-policy-desk/src/desk.jsx"]) == {"ui"}
    assert deployed(["api/app.py"]) == {"backend"}
    assert deployed(["orchestrator/src/orch/model.py"]) == {"router", "backend"}  # both images hold orch/
    assert deployed(["rag/config.py"]) == {"embedder", "backend"}
    assert deployed(["rag/retrieval.py"]) == {"backend"}


def test_tests_docs_and_workflows_redeploy_nothing():
    assert plan(["api/tests/test_api.py", "rag/tests/test_store.py", "ui/navisio-policy-desk/server/desk.test.mjs",
                 "docs/operations.md", ".github/workflows/deploy.yml", "orchestrator/tests/test_orch.py"], "") == NOTHING


def test_only_the_knowledge_base_pin_redeploys_the_backend():
    training_data = "--- a/.env.example\n+++ b/.env.example\n-DATA_ROUTER_REV=aaa\n+DATA_ROUTER_REV=bbb\n"
    knowledge_base = "--- a/.env.example\n+++ b/.env.example\n-DATA_KB_REV=aaa\n+DATA_KB_REV=bbb\n"
    assert plan([".env.example"], training_data) == NOTHING
    assert deployed([".env.example"], knowledge_base) == {"backend"}

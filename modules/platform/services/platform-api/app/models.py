"""Compatibility exports; request contracts are owned by each business module."""
from modules._shared.contracts import StrictModel as _StrictModel
from modules.platform.modules.scenarios.contracts.requests import (
    ScenarioCreate, ScenarioUpdate, CaptureExistingScenarioRequest
)
from modules.simulation.modules.live_engine.contracts.requests import (
    EngineConnect, MapLoad, RunStart, RunCreate, ExecutionPreflightRequest, EnvironmentUpdate, VehicleControl
)
from modules.platform.modules.projects.contracts.requests import (
    ProjectCreate, ProjectUpdate
)
from modules.platform.modules.resource_library.contracts.requests import (
    ResourceCreate, ResourceUpdate
)
from modules.algorithm_center.contracts.requests import (
    AlgorithmCreate, AlgorithmUpdate
)
from modules.platform.modules.tasks.contracts.requests import (
    TaskCreate, TestPlanCreate, TestPlanUpdate, TestTaskCreate, TestTaskUpdate
)
from modules.platform.modules.requirements.contracts.requests import (
    RequirementCreate, RequirementUpdate, DefectCreate, DefectUpdate, AcceptanceCreate
)
from modules.platform.modules.evaluation.contracts.requests import (
    MetricCreate, MetricUpdate, RuleCreate, EvaluateRequest
)
from modules.platform.modules.system.contracts.requests import (
    UserCreate, UserUpdate
)
from modules.data_storage.modules.data_center.contracts.requests import (
    ArchivePolicyCreate, ExportCreate, CleanupRequest
)

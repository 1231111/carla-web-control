from fastapi import APIRouter
from application.runtime.participant_plans import ApplyParticipants, StopParticipants


def participant_router(service):
    router = APIRouter(prefix="/api/scenario/participants", tags=["场景参与者"])

    @router.get("")
    def status():
        return service.status()

    @router.get("/blueprints")
    def blueprints():
        return service.blueprints()

    @router.post("/apply")
    def apply(command: ApplyParticipants):
        return service.apply(command)

    @router.post("/stop")
    def stop(command: StopParticipants):
        return service.stop(command)

    return router

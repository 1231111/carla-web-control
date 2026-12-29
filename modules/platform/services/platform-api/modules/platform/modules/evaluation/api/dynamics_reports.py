"""Read-only Run evidence query through narrow source ports, without a host context."""
from copy import deepcopy


def dynamics_report_query(*, task_for_run, is_fleet, fleet_record, replay_record,
                          evaluations, build_report, dynamics_binding, fleet_unavailable):
    def query(run_id):
        task = task_for_run(run_id)
        if is_fleet(task):
            try:
                record = fleet_record(task, run_id)
            except fleet_unavailable:
                return None
            report = record.get('report') or {}
            if report.get('dynamicsReport'):
                return deepcopy(report['dynamicsReport'])
            snapshot = record['simulationSnapshot']
            return build_report(snapshot.get('dynamicsBinding'), snapshot.get('dynamicsResources'), {})
        try:
            replay = replay_record(run_id)
        except (FileNotFoundError, ValueError):
            replay = None
        if replay and replay.get('simulationSnapshot'):
            snapshot = replay['simulationSnapshot']
            binding = dynamics_binding(snapshot)
            rows = snapshot['components']['resources']['value']
            rows = [{**row, 'vehicleKey': row.get('vehicleKey', 'ego')} for row in rows] if binding else []
            receipts = (replay.get('recording') or {}).get('dynamicsReceipts') or {}
            return build_report(binding, rows, {'ego': receipts} if receipts else {})
        evaluation = next((row for row in evaluations() if row.get('runId') == run_id), None)
        return deepcopy(evaluation['dynamicsReport']) if evaluation and evaluation.get('dynamicsReport') else None
    return query

"""Public draft-task command; storage and state remain owned by tasks."""
from ..domain.modeling_candidates import ModelingCandidateCommand


def candidate_command(provider, read_document):
    return ModelingCandidateCommand(provider, read_document)

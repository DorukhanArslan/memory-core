from __future__ import annotations


from uuid import UUID


def portable_jobs(jobs, supplied, minted):
    result = []
    for job in jobs:
        if job["id"] in supplied:
            result.append(job)
            continue
        key, identifier = job["declarationKey"], job["id"]
        if UUID(identifier).version != 4 or str(UUID(identifier)) != identifier:
            raise ValueError("Generated task has no canonical UUID4 identity")
        if minted.setdefault(key, identifier) != identifier or len(set(minted.values())) != len(minted):
            raise ValueError("Generated task lost its unique declaration or durable identity")
        result.append({**job, "id": {"declarationKey": key}})
    return result

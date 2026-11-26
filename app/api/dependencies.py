from dataclasses import dataclass

from fastapi import Header, HTTPException, Request


@dataclass(frozen=True)
class Profile:
    fleet_id: str
    owner: str
    chief: bool = False


PROFILES = {
    "mechanic": Profile("demo", "mechanic"),
    "chief": Profile("demo", "chief", True),
    "training": Profile("training", "mechanic"),
}


def profile(x_demo_profile: str = Header(default="mechanic")) -> Profile:
    membership = PROFILES.get(x_demo_profile)
    if membership is None:
        raise HTTPException(403, "Профиль не имеет доступа к парку.")
    return membership


def database(request: Request):
    with request.app.state.pool.connection() as connection:
        yield connection

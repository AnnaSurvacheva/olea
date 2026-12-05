from notifications.domain import DeviceRegistration, DeviceRepository, PushTarget


class RegisterDevice:
    def __init__(self, repository: DeviceRepository) -> None:
        self.repository = repository

    async def execute(self, user_id: int, target: PushTarget) -> DeviceRegistration:
        return await self.repository.upsert(user_id, target)

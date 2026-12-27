"""The writing capability's declared operations.

An operation is metadata only: its stable ID, the OpenAPI operation ID it binds
to, the effects it may have and the help topic it opens.
"""

from app.kernel.operations import Effect, Operation

_RESTORE_BINDING = (
    "restore_scene_version_api_writing_scenes__scene_id__versions__version_id__restore_post"
)

OPERATIONS = (
    Operation(
        id="writing.restore-scene-version",
        binding=_RESTORE_BINDING,
        effects=(Effect.WRITE,),
        help="writing.workspace",
    ),
)

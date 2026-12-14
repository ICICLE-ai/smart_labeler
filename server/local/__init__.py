"""
Smart Labeler Local: everything the self-hosted (SMART_LABELER_MODE=local) build
needs that the hosted Tapis deployment does not.

Hosted mode never imports this package except for `local.settings.IS_LOCAL`, so
nothing here may be imported at module level from shared code unless guarded by it.
"""

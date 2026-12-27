from caciarabot.telegram import handlers, settings_menu

# The settings router goes first: the main one ends in a catch-all message
# handler, which would swallow /settings.
routers = (settings_menu.router, handlers.router)

__all__ = ["routers"]

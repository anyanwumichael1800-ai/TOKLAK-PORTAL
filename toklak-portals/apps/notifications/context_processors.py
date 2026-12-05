from .services import unread_count


def unread(request):
    school = getattr(request, "school", None)
    user = getattr(request, "user", None)
    if school is None or user is None or not user.is_authenticated:
        return {}
    return {"unread_notifications": unread_count(user, school)}

"""A link to something that has since been deleted -- a category merged away,
a question removed, a packet renamed and rebuilt -- answers "not found"
rather than a server error. Views look things up with `.objects.get(id=...)`
all over (well over a hundred of them), so this is caught once here instead
of in each."""

from django.core.exceptions import ObjectDoesNotExist
from django.core.handlers.exception import response_for_exception
from django.http import Http404


class MissingObjectIsNotFound:

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        if isinstance(exception, ObjectDoesNotExist):
            return response_for_exception(request, Http404(str(exception)))
        return None

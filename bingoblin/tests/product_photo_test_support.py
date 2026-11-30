"""Generated photo bytes and a scripted stand-in for requests.Session, so photo tests never touch the network."""

import io
from dataclasses import dataclass, field


def generated_image_bytes(image_format: str = 'PNG', size: tuple[int, int] = (24, 16), color=(200, 40, 40)) -> bytes:
    from PIL import Image

    encoded = io.BytesIO()
    Image.new('RGB', size, color).save(encoded, format=image_format)
    return encoded.getvalue()


@dataclass
class FakePhotoResponse:
    """Streams body in chunk_size pieces; error_after_first_chunk is raised while streaming, after one chunk."""

    status_code: int = 200
    body: bytes = b''
    headers: dict = field(default_factory=dict)
    chunk_size: int = 1024
    error_after_first_chunk: Exception | None = None
    closed: bool = False

    def iter_content(self, chunk_size: int = 1):
        for start in range(0, max(len(self.body), 1), self.chunk_size):
            yield self.body[start : start + self.chunk_size]
            if self.error_after_first_chunk is not None:
                raise self.error_after_first_chunk

    def close(self) -> None:
        self.closed = True


def photo_response(image_bytes: bytes | None = None, **overrides) -> FakePhotoResponse:
    return FakePhotoResponse(body=generated_image_bytes() if image_bytes is None else image_bytes, **overrides)


@dataclass(frozen=True)
class SentPhotoRequest:
    method: str
    url: str
    keyword_arguments: dict


class FakePhotoSession:
    """Answers each request with the next scripted answer (a FakePhotoResponse, or an exception to raise), then with
    default_answer once the script is used up; sent_requests is shared by every session one factory hands out."""

    def __init__(self, *answers, default_answer=None, sent_requests: list | None = None):
        self.remaining_answers = list(answers)
        self.default_answer = default_answer
        self.sent_requests = [] if sent_requests is None else sent_requests

    def request(self, method, url, **keyword_arguments):
        self.sent_requests.append(SentPhotoRequest(method, url, keyword_arguments))
        answer = self.remaining_answers.pop(0) if self.remaining_answers else self.default_answer
        if answer is None:
            raise AssertionError(f'unexpected photo request {method} {url}')
        if isinstance(answer, Exception):
            raise answer
        return answer

    def close(self) -> None:
        pass

    def factory(self):
        return lambda: self

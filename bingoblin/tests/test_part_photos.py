"""The supplier product photo as the image of a part a receive creates: the download rules on their own, and the
receive end to end inside InvenTree's test runner. Photos come from FakePhotoSession; nothing reaches the network."""

import io
import os
import unittest
from unittest import mock

import requests
from PIL import Image

from company.models import Company
from part.models import Part
from stock.models import StockItem

from bingoblin.scanner.scanned_label import Supplier
from bingoblin.suppliers.product_photos import (
    MAXIMUM_PHOTO_BYTES,
    ProductPhotoDownloader,
    ProductPhotoRefused,
    checked_photo_url,
    clean_photo_from,
    photo_file_name_for,
    product_photo_source_for,
)
from bingoblin.tests.digikey_api_test_support import json_response, recorded_body, recorded_response
from bingoblin.tests.product_photo_test_support import (
    FakePhotoResponse,
    FakePhotoSession,
    generated_image_bytes,
    photo_response,
)
from bingoblin.tests.test_identify_integration import PRODUCT_33R0, STACKPOLE_EXACT_NAME
from bingoblin.tests.test_receive_integration import ReceiveTestCase, product_33r0_with_category_chain

RECORDED_PHOTO_URL = 'https://mm.digikey.com/Volume0/opasdata/d220001/medias/images/639/0805-RMCF-Series.jpg'
DIGIKEY_HOSTS = frozenset({'mm.digikey.com'})


def digikey_photo_source(photo_url: str | None = RECORDED_PHOTO_URL):
    return product_photo_source_for(Supplier.DIGIKEY, photo_url)


def downloader_answering(*answers, **downloader_options) -> tuple[ProductPhotoDownloader, FakePhotoSession]:
    session = FakePhotoSession(*answers)
    return ProductPhotoDownloader(session_factory=session.factory(), **downloader_options), session


def product_33r0_with_photo_url(photo_url: str | None):
    body = recorded_body(PRODUCT_33R0)
    body['Product']['PhotoUrl'] = photo_url
    return json_response(200, body)


class PhotoUrlRulesTest(unittest.TestCase):
    def test_digikey_photo_hosts_are_only_the_recorded_media_host(self):
        self.assertEqual(digikey_photo_source().allowed_hosts, DIGIKEY_HOSTS)

    def test_mouser_photos_come_only_from_mouser_s_host(self):
        mouser_hosts = product_photo_source_for(Supplier.MOUSER, 'x').allowed_hosts
        self.assertEqual(
            checked_photo_url('https://www.mouser.com/images/x.jpg', mouser_hosts), 'https://www.mouser.com/images/x.jpg'
        )
        with self.assertRaises(ProductPhotoRefused):
            checked_photo_url('https://mm.digikey.com/a.jpg', mouser_hosts)

    def test_protocol_relative_links_get_https(self):
        self.assertEqual(checked_photo_url('//mm.digikey.com/a.jpg', DIGIKEY_HOSTS), 'https://mm.digikey.com/a.jpg')

    def test_no_url_http_other_hosts_and_credentials_are_refused(self):
        for url in (None, '', 'http://mm.digikey.com/a.jpg', 'ftp://mm.digikey.com/a.jpg', 'https://evil.example/a.jpg',
                    'https://mm.digikey.com.evil.example/a.jpg', 'https://user:pw@mm.digikey.com/a.jpg', 'file:///etc/passwd'):
            with self.subTest(url), self.assertRaises(ProductPhotoRefused):
                checked_photo_url(url, DIGIKEY_HOSTS)

    def test_file_names_come_from_the_mpn_and_are_safe(self):
        self.assertEqual(photo_file_name_for('RMCF0805FT33R0', 'jpg'), 'RMCF0805FT33R0.jpg')
        self.assertEqual(photo_file_name_for('../../etc/pass wd', 'png'), 'etc_pass_wd.png')
        self.assertEqual(photo_file_name_for('BAT54/7-F#', 'png'), 'BAT54_7-F.png')
        self.assertEqual(photo_file_name_for('///', 'png'), 'part.png')
        self.assertLessEqual(len(photo_file_name_for('X' * 500, 'png')), 84)


class PhotoDownloadTest(unittest.TestCase):
    def test_a_photo_is_streamed_without_following_redirects_and_within_the_timeout(self):
        downloader, session = downloader_answering(photo_response(b'abc'))
        self.assertEqual(downloader.downloaded_photo_bytes(digikey_photo_source()), b'abc')
        (sent,) = session.sent_requests
        self.assertEqual((sent.method, sent.url), ('GET', RECORDED_PHOTO_URL))
        self.assertIs(sent.keyword_arguments['allow_redirects'], False)
        self.assertIs(sent.keyword_arguments['stream'], True)
        connect_seconds, read_seconds = sent.keyword_arguments['timeout']
        self.assertLessEqual(connect_seconds, read_seconds)
        self.assertLessEqual(read_seconds, 10.0)

    def test_a_redirect_on_the_same_host_is_followed_and_to_another_host_refused(self):
        same_host = FakePhotoResponse(status_code=302, headers={'location': '/other/b.jpg'})
        downloader, session = downloader_answering(same_host, photo_response(b'b'))
        self.assertEqual(downloader.downloaded_photo_bytes(digikey_photo_source()), b'b')
        self.assertEqual(session.sent_requests[1].url, 'https://mm.digikey.com/other/b.jpg')

        for location in ('https://evil.example/b.jpg', 'http://mm.digikey.com/b.jpg', '//evil.example/b.jpg'):
            with self.subTest(location):
                downloader, session = downloader_answering(FakePhotoResponse(status_code=301, headers={'location': location}))
                with self.assertRaisesRegex(ProductPhotoRefused, 'another host'):
                    downloader.downloaded_photo_bytes(digikey_photo_source())
                self.assertEqual(len(session.sent_requests), 1)

    def test_endless_redirects_are_refused(self):
        loop = FakePhotoResponse(status_code=302, headers={'location': RECORDED_PHOTO_URL})
        downloader, _ = downloader_answering(loop, loop, loop, loop, loop)
        with self.assertRaisesRegex(ProductPhotoRefused, 'too many'):
            downloader.downloaded_photo_bytes(digikey_photo_source())

    def test_an_http_error_is_refused(self):
        downloader, _ = downloader_answering(FakePhotoResponse(status_code=404))
        with self.assertRaisesRegex(ProductPhotoRefused, 'HTTP 404'):
            downloader.downloaded_photo_bytes(digikey_photo_source())

    def test_a_declared_or_streamed_size_over_the_cap_is_refused(self):
        declared = FakePhotoResponse(body=b'x', headers={'content-length': str(MAXIMUM_PHOTO_BYTES + 1)})
        downloader, _ = downloader_answering(declared)
        with self.assertRaisesRegex(ProductPhotoRefused, 'larger than'):
            downloader.downloaded_photo_bytes(digikey_photo_source())
        streamed = FakePhotoResponse(body=b'x' * 40, chunk_size=8)
        downloader, _ = downloader_answering(streamed, maximum_bytes=20)
        with self.assertRaisesRegex(ProductPhotoRefused, 'larger than'):
            downloader.downloaded_photo_bytes(digikey_photo_source())

    def test_timeouts_and_connection_errors_are_refused(self):
        for error in (requests.ConnectTimeout(), requests.ReadTimeout(), requests.ConnectionError()):
            with self.subTest(type(error).__name__):
                downloader, _ = downloader_answering(error)
                with self.assertRaises(ProductPhotoRefused):
                    downloader.downloaded_photo_bytes(digikey_photo_source())
        downloader, _ = downloader_answering(FakePhotoResponse(body=b'x' * 20, chunk_size=4, error_after_first_chunk=requests.ReadTimeout()))
        with self.assertRaisesRegex(ProductPhotoRefused, 'timed out'):
            downloader.downloaded_photo_bytes(digikey_photo_source())

    def test_a_slow_trickle_is_cut_off_at_the_total_deadline(self):
        ticks = iter(range(0, 1000, 4))
        downloader, _ = downloader_answering(FakePhotoResponse(body=b'x' * 100, chunk_size=1), clock=lambda: next(ticks))
        with self.assertRaisesRegex(ProductPhotoRefused, 'timed out'):
            downloader.downloaded_photo_bytes(digikey_photo_source())


class PhotoCleaningTest(unittest.TestCase):
    def test_jpeg_png_webp_and_gif_are_re_encoded(self):
        for image_format, extension in (('JPEG', 'jpg'), ('PNG', 'png'), ('WEBP', 'png'), ('GIF', 'png')):
            with self.subTest(image_format):
                clean = clean_photo_from(generated_image_bytes(image_format))
                self.assertEqual(clean.file_extension, extension)
                with Image.open(io.BytesIO(clean.image_bytes)) as reopened:
                    self.assertEqual(reopened.size, (24, 16))

    def test_appended_payloads_and_metadata_do_not_survive(self):
        payload = b'<script>alert(1)</script>PK\x03\x04polyglot'
        clean = clean_photo_from(generated_image_bytes('PNG') + payload)
        self.assertNotIn(b'polyglot', clean.image_bytes)

        exif = Image.Exif()
        exif[0x010E] = 'secret description'
        encoded = io.BytesIO()
        Image.new('RGB', (8, 8)).save(encoded, format='JPEG', exif=exif)
        clean = clean_photo_from(encoded.getvalue())
        self.assertNotIn(b'secret description', clean.image_bytes)

    def test_non_images_truncated_images_and_other_formats_are_refused(self):
        bmp = io.BytesIO()
        Image.new('RGB', (4, 4)).save(bmp, format='BMP')
        svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
        for raw in (b'', b'<html>not found</html>', svg, bmp.getvalue(), generated_image_bytes('PNG')[:40]):
            with self.subTest(raw[:12]), self.assertRaisesRegex(ProductPhotoRefused, 'not a JPEG'):
                clean_photo_from(raw)

    def test_huge_pictures_are_shrunk(self):
        clean = clean_photo_from(generated_image_bytes('PNG', size=(3000, 1500)))
        with Image.open(io.BytesIO(clean.image_bytes)) as reopened:
            self.assertEqual(reopened.size, (2048, 1024))


class ReceivePartPhotoTest(ReceiveTestCase):
    def setUp(self):
        super().setUp()
        self.manufacturer(STACKPOLE_EXACT_NAME)

    def media_files(self) -> list[str]:
        return [os.path.join(directory, name) for directory, _, names in os.walk(self.media_root) for name in names]

    def received_part(self, data) -> Part:
        self.assertEqual(data['outcome'], 'received', data['message'])
        return Part.objects.get(pk=data['stock_item']['part_id'])

    def assert_received_without_photo(self, data, notice_fragment: str):
        part = self.received_part(data)
        self.assertFalse(part.image)
        self.assertFalse(data['part_photo_attached'])
        (notice,) = data['notices']
        self.assertIn('photo was not added', notice)
        self.assertIn(notice_fragment, notice)
        self.assertEqual(self.media_files(), [])

    def test_identify_says_the_photo_will_be_added_to_a_new_part(self):
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        self.assertTrue(self.identify()['receive_plan']['photo_will_be_added'])
        self.assertEqual(self.photo_session.sent_requests, [])

    def test_the_photo_becomes_the_new_parts_image(self):
        self.digikey_answers(product_33r0_with_category_chain())
        self.answer_photo_requests_with(photo_response(generated_image_bytes('JPEG')))
        data = self.receive(part_category_id=self.resistors.pk)
        part = self.received_part(data)
        self.assertTrue(data['part_photo_attached'])
        self.assertEqual(data['notices'], [])
        self.assertEqual([each.url for each in self.photo_session.sent_requests], [RECORDED_PHOTO_URL])
        self.assertRegex(part.image.name, r'^part_images/RMCF0805FT33R0(_\w+)?\.jpg$')
        with Image.open(part.image.path) as stored:
            self.assertEqual((stored.format, stored.size), ('JPEG', (24, 16)))
        self.assertTrue(part.image.path.startswith(self.media_root))
        self.assertTrue(os.path.isfile(part.image.thumbnail.path))

    def test_non_image_bytes_leave_the_part_without_an_image(self):
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        self.answer_photo_requests_with(photo_response(b'<html>Access denied</html>'))
        self.assert_received_without_photo(self.receive(part_category_id=self.resistors.pk), 'not a JPEG')

    def test_an_oversized_stream_is_cut_off(self):
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        oversized = generated_image_bytes('PNG') + b'\0' * MAXIMUM_PHOTO_BYTES
        self.answer_photo_requests_with(FakePhotoResponse(body=oversized, chunk_size=1024 * 1024))
        self.assert_received_without_photo(self.receive(part_category_id=self.resistors.pk), 'larger than 5 MB')

    def test_a_disallowed_host_is_never_asked(self):
        self.digikey_answers(*(product_33r0_with_photo_url('https://images.example.com/x.jpg') for _ in range(2)))
        self.assertFalse(self.identify()['receive_plan']['photo_will_be_added'])
        self.assert_received_without_photo(self.receive(part_category_id=self.resistors.pk), '"images.example.com"')
        self.assertEqual(self.photo_session.sent_requests, [])

    def test_plain_http_is_never_asked(self):
        self.digikey_answers(*(product_33r0_with_photo_url(RECORDED_PHOTO_URL.replace('https:', 'http:')) for _ in range(2)))
        self.assertFalse(self.identify()['receive_plan']['photo_will_be_added'])
        self.assert_received_without_photo(self.receive(part_category_id=self.resistors.pk), 'not https')
        self.assertEqual(self.photo_session.sent_requests, [])

    def test_a_product_without_a_photo(self):
        self.digikey_answers(*(product_33r0_with_photo_url(None) for _ in range(2)))
        self.assertFalse(self.identify()['receive_plan']['photo_will_be_added'])
        self.assert_received_without_photo(self.receive(part_category_id=self.resistors.pk), 'no product photo')

    def test_a_timeout(self):
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        self.answer_photo_requests_with(requests.ReadTimeout())
        self.assert_received_without_photo(self.receive(part_category_id=self.resistors.pk), 'timed out')

    def test_a_server_error(self):
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        self.answer_photo_requests_with(FakePhotoResponse(status_code=503))
        self.assert_received_without_photo(self.receive(part_category_id=self.resistors.pk), 'HTTP 503')

    def test_a_failing_part_save_removes_the_stored_file(self):
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        real_save = Part.save

        def refuse_saving_an_image(part, *arguments, **keyword_arguments):
            if part.image:
                raise RuntimeError('database went away')
            return real_save(part, *arguments, **keyword_arguments)

        with mock.patch.object(Part, 'save', refuse_saving_an_image):
            data = self.receive(part_category_id=self.resistors.pk)
        self.assert_received_without_photo(data, 'could not store it')

    def test_setting_off_downloads_nothing_and_says_nothing(self):
        self.plugin.set_setting('DOWNLOAD_PART_PHOTOS', False)
        self.digikey_answers(recorded_response(PRODUCT_33R0), recorded_response(PRODUCT_33R0))
        self.assertFalse(self.identify()['receive_plan']['photo_will_be_added'])
        data = self.receive(part_category_id=self.resistors.pk)
        part = self.received_part(data)
        self.assertFalse(part.image)
        self.assertFalse(data['part_photo_attached'])
        self.assertEqual(data['notices'], [])
        self.assertEqual(self.photo_session.sent_requests, [])

    def test_the_setting_is_on_by_default(self):
        self.assertIs(self.plugin.download_part_photos_setting(), True)

    def test_adding_stock_to_an_existing_part_downloads_nothing(self):
        stackpole = self.manufacturer_part(Company.objects.get(name=STACKPOLE_EXACT_NAME), 'RMCF0805FT33R0')
        self.digikey_answers(recorded_response(PRODUCT_33R0), recorded_response(PRODUCT_33R0))
        self.assertFalse(self.identify()['receive_plan']['photo_will_be_added'])
        data = self.receive()
        self.assertEqual(data['stock_item']['part_id'], stackpole.part.pk)
        self.assertFalse(data['part_photo_attached'])
        self.assertEqual(data['notices'], [])
        self.assertFalse(Part.objects.get(pk=stackpole.part.pk).image)
        self.assertEqual(self.photo_session.sent_requests, [])

    def test_a_replayed_receive_downloads_nothing_again(self):
        receive_id = '0b9a6f1e-2c3d-4e5f-8a7b-6c5d4e3f2a1b'
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        first = self.receive(part_category_id=self.resistors.pk, receive_id=receive_id)
        self.assertTrue(first['part_photo_attached'])
        self.assertEqual(len(self.photo_session.sent_requests), 1)
        stored_files = self.media_files()

        retry = self.receive(part_category_id=self.resistors.pk, receive_id=receive_id)
        self.assertEqual(retry['outcome'], 'received')
        self.assertTrue(retry['part_photo_attached'])
        self.assertEqual(len(self.photo_session.sent_requests), 1)
        self.assertEqual(self.media_files(), stored_files)

    def test_a_receive_that_rolls_back_leaves_no_photo_file(self):
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        with mock.patch.object(StockItem, 'save', side_effect=RuntimeError('disk on fire')):
            data = self.receive(part_category_id=self.resistors.pk)
        self.assertEqual(data['outcome'], 'receive_failed')
        self.assertFalse(Part.objects.exists())
        self.assertEqual(self.photo_session.sent_requests, [])
        self.assertEqual(self.media_files(), [])

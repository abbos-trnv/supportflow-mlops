"""A malformed event must be rejected before any DB query and sent to the DLQ."""
from types import SimpleNamespace
from unittest.mock import Mock,patch
from app.worker import process

channel=Mock()
with patch('app.worker.connect') as connection:
    process(channel,SimpleNamespace(delivery_tag=7),b'{"ticket_id":"not-a-uuid"}',None,None)
    connection.assert_not_called()
channel.basic_nack.assert_called_once_with(7,requeue=False)
channel.basic_ack.assert_not_called()
print('PASS: malformed UUID rejected to dead-letter queue without DB retry loop')

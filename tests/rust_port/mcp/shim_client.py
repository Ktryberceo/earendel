"""The job process the Rust server starts during run_tests.py: relays the job spec to the test
process (127.0.0.1:<port>, where the test's own runner, e.g. FakeJob, runs) and its JSON-line
answers back to the Rust server's CommandRunner.

    python3 -B shim_client.py <port>
"""
import socket
import sys


def main():
    spec = sys.stdin.buffer.read()
    with socket.create_connection(('127.0.0.1', int(sys.argv[1]))) as connection:
        connection.sendall(spec.strip() + b'\n')
        connection.shutdown(socket.SHUT_WR)
        while chunk := connection.recv(65536):
            sys.stdout.buffer.write(chunk)
            sys.stdout.buffer.flush()


if __name__ == '__main__':
    main()

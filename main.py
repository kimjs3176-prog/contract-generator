"""기술이전계약서 생성기 실행 진입점."""
import sys

if __name__ == "__main__":
    from contractgen.app import run
    sys.exit(run())

CC ?= cc

.PHONY: all test run clean

all: hello

hello: main.c
	$(CC) -o build/hello main.c

test: hello
	./build/hello --self-test

run: hello
	./build/hello

clean:
	rm -f build/hello

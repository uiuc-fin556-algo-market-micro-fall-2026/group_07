CXX ?= g++
CXXFLAGS ?= -std=c++17 -O2 -Wall -Wextra -Wpedantic
PYTHON ?= python3

.PHONY: all demo test
all: build/iex_parser

build/iex_parser: parsers/iex/main.cpp
	mkdir -p build
	$(CXX) $(CXXFLAGS) $< -lz -o $@

demo: all
	$(PYTHON) scripts/make_sample.py data/raw/SYNTHETIC_SPY.pcap
	./build/iex_parser data/raw/SYNTHETIC_SPY.pcap data/parsed/iex/synthetic-demo

test: all
	$(PYTHON) -m unittest discover -s tests -v

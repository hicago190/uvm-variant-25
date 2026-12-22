.PHONY: test spec copy rotate

test:
	python3 -m unittest discover -s tests -v

spec:
	./run.sh assemble examples/spec_load_constant.yaml output/spec_load.bin --test
	./run.sh assemble examples/spec_read_memory.yaml output/spec_read.bin --test
	./run.sh assemble examples/spec_write_memory.yaml output/spec_write.bin --test
	./run.sh assemble examples/spec_rotate_left.yaml output/spec_rol.bin --test

copy:
	./run.sh assemble examples/copy_array.yaml output/copy.bin
	./run.sh run output/copy.bin output/copy.csv --range 200 209

rotate:
	@for n in 1 2 3; do \
	  ./run.sh assemble examples/rotate_case_$$n.yaml output/rotate_$$n.bin; \
	  ./run.sh run output/rotate_$$n.bin output/rotate_$$n.csv --range 220 229; \
	done

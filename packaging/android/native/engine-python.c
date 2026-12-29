/* The Python engine's program on Android (DGO-4049): python.org publishes the interpreter there as a library alone, and
 * a phone runs only what its APK carries as lib*.so. This is that library's own command line, and nothing more. */
extern int Py_BytesMain(int argc, char **argv);

int main(int argc, char **argv) { return Py_BytesMain(argc, argv); }

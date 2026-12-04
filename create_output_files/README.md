# Create Output Files

Create `nr_of_files` output files.
Files have random text content, their size is `file_size`.

## Run Script Locally

```shell
python create_output_files/create_files.py --nr_of_files=2 --file_size="1.5 MiB"
```

# Create Datums with Metadata

`create_datums_with_metadata.py` creates `nr_of_files` small text files, each with random metadata
averaging `metadata_bytes` bytes as JSON.

The `create-datums-with-metadata` pipeline runs it as a task with one execution per `batch` value,
to fill a project with many datums from many executions. The counts are hard-coded in `valohai.yaml`.

```shell
just create-datums-with-metadata
```

Done. It is a project in Python.

I made 2021-11-24.jpg (JPEG, 32 × 32, 697 B), 2022-12-31.jpg (JPEG, 32 × 32, 718 B), 2023-01-02.jpg (JPEG, 32 × 32, 701 B), 2024-05-17.jpg (JPEG, 32 × 32, 751 B), 2024-05-18.jpg (JPEG, 32 × 32, 719 B), c.jpg (JPEG, 32 × 32, 669 B), corrupt.jpg (its bytes are not a JPEG, 25 B), d.jpg (JPEG, 32 × 32, 693 B).

How to use it: python3 main.py <folder> — renames the .jpg files directly inside the folder to their EXIF date (e.g. 2024-05-17.jpg). Files with no readable EXIF date or whose target name exists are left unchanged; no file is overwritten or deleted.

- What Arc did not run: No real photo folder of the person's was provided, so the script was verified on generated sample JPEGs with EXIF dates (sub-IFD DateTimeOriginal, main-IFD DateTime, no EXIF, unparseable dates, corrupt files, uppercase .JPG, pre-named files) and edge cases (missing folder, empty folder, missing argu
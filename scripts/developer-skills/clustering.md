description: Grouping records by similarity from scratch (k-means): scaling features, several restarts, choosing the number of groups, describing each group in plain words.

# Clustering from scratch (k-means)

- Scale every feature before measuring distances (z-score on the data, or min-max), otherwise
  the feature with the largest numbers decides alone.
- One run of k-means stops at the nearest local optimum, which is often a poor split. Run it
  from several starting points (10 or more, k-means++ seeding, different seeds) and keep the run
  with the lowest within-cluster sum of squared distances. Report that sum.
- When the person does not give the number of groups, try k = 2..8 and pick it from the elbow of
  the sum of squares (or the best silhouette), and say which k and why.
- Describe each group by how its averages differ from the overall average, in the person's
  words ("spend twice the average, last purchase 9 days ago"), not by its index.
- Seed your own generator (`random.Random(seed)`), never the global one, so runs repeat.

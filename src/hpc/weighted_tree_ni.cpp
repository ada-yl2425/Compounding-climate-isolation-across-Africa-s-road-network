// Exact sum of source-target gravity weights along one predecessor tree.
// Sorted-CSR Dijkstra defines deterministic ties; parallel projection is external.
#include <cstdint>
#include <vector>
#include <algorithm>
extern "C" int accumulate_tree(int n, const int32_t* pred, const int32_t* ptr,
 const int32_t* adj, const int32_t* edge_id, const int32_t* targets,
 const double* weights, int nt, double* scores) {
 if(n<=0 || nt<0) return -1;
 std::vector<uint8_t> active(n,0); std::vector<int32_t> children(n,0), nodes, queue;
 std::vector<double> flow(n,0.0); nodes.reserve(n/4); queue.reserve(n/4);
 for(int k=0;k<nt;k++) {
  int v=targets[k]; if(v<0 || v>=n) return -1;
  flow[v]+=weights[k]; int steps=0;
  while(v>=0) {
   if(v>=n || ++steps>n) return -2;
   if(active[v]) break;
   active[v]=1; nodes.push_back(v); v=pred[v];
  }
 }
 for(int v:nodes) if(pred[v]>=0) children[pred[v]]++;
 for(int v:nodes) if(children[v]==0) queue.push_back(v);
 size_t processed=0;
 while(processed<queue.size()) {
  int v=queue[processed++], p=pred[v]; if(p<0) continue;
  const int32_t* begin=adj+ptr[v]; const int32_t* end=adj+ptr[v+1];
  const int32_t* found=std::lower_bound(begin,end,p);
  if(found==end || *found!=p) return -3;
  scores[edge_id[found-adj]]+=flow[v]; flow[p]+=flow[v];
  if(--children[p]==0) queue.push_back(p);
 }
 return processed==nodes.size()?0:-4;
}

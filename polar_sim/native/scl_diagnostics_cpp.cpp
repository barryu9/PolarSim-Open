// Independent all-zero SCL diagnostics. Legacy sampling DLLs remain immutable.
// Reuse the exact reference f/g arithmetic and partial-sum update functions.
#define PyInit__scl_step_decoder_cpp PyInit__scl_fer_unused_reference
#include "scl_step_decoder_cpp.cpp"
#undef PyInit__scl_step_decoder_cpp

#include <memory>

namespace {

struct FerWorkspace {
    int N, L, depth, first_pruned = -1;
    std::vector<std::int8_t> word;
    std::vector<double> pm, p, candidates, ordered;
    std::vector<std::int8_t> c, u;
    std::vector<npy_bool> active;
    std::vector<unsigned char> keep, before, after;
    std::vector<int> available, clones;

    FerWorkspace(int n, int l)
        : N(n), L(l), pm(l), p(static_cast<std::size_t>(n - 1) * l),
          candidates(2 * l), ordered(2 * l),
          c(static_cast<std::size_t>(n - 1) * 2 * l),
          u(static_cast<std::size_t>(n) * l), active(l), keep(2 * l),
          before(l), after(l), available(l), clones(l) {
        word.resize(N);
        depth = 0;
        for (int value = N; value > 1; value >>= 1) ++depth;
    }

    // Each path's buffers are contiguous, so cloning uses bulk copies rather
    // than strided loads/stores across every other path's state.
    std::int8_t &decision(int bit, int path) {
        return u[static_cast<std::size_t>(path) * N + bit];
    }
    std::int8_t decision(int bit, int path) const {
        return u[static_cast<std::size_t>(path) * N + bit];
    }

    void update_sums(int phi, const std::int64_t *lambda,
                     const std::int64_t *bit_layer, int path) {
        if (phi % 2 != 1 || phi == N - 1) return;
        auto *state = c.data() + static_cast<std::size_t>(path) * (N - 1) * 2;
        const int layer = static_cast<int>(bit_layer[phi]);
        for (int i_layer = 0; i_layer < layer; ++i_layer) {
            const int first = static_cast<int>(lambda[i_layer]);
            const int second = static_cast<int>(lambda[i_layer + 1]);
            for (int beta = first; beta < 2 * first; ++beta) {
                const int left = state[(beta - 1) * 2];
                const int right = state[(beta - 1) * 2 + 1];
                state[(beta + first - 1) * 2 + 1] = static_cast<std::int8_t>((left + right) % 2);
                state[(beta + second - 1) * 2 + 1] = state[(beta - 1) * 2 + 1];
            }
        }
        const int first = static_cast<int>(lambda[layer]);
        const int second = static_cast<int>(lambda[layer + 1]);
        for (int beta = first; beta < 2 * first; ++beta) {
            const int left = state[(beta - 1) * 2];
            const int right = state[(beta - 1) * 2 + 1];
            state[(beta + first - 1) * 2] = static_cast<std::int8_t>((left + right) % 2);
            state[(beta + second - 1) * 2] = state[(beta - 1) * 2 + 1];
        }
    }

    void propagate(int phi, const std::int64_t *lambda,
                   const std::int64_t *llr_layer, const double *llr, int options) {
        const int layer = static_cast<int>(llr_layer[phi]);
        for (int path = 0; path < L; ++path) {
            // A newly cloned path inherits all necessary state from a live
            // source. Inactive paths' computations cannot affect any decision.
            if ((options & 4) && !active[path]) continue;
            auto *state = p.data() + static_cast<std::size_t>(path) * (N - 1);
            const auto *partial = c.data() + static_cast<std::size_t>(path) * (N - 1) * 2;
            int first, second, top_layer;
            if (phi == 0) {
                first = static_cast<int>(lambda[depth - 1]);
                for (int beta = 0; beta < first; ++beta) {
                    state[beta + first - 1] = f_min_sum(llr[beta], llr[beta + first]);
                }
                top_layer = depth - 2;
            } else if (phi == N / 2) {
                first = static_cast<int>(lambda[depth - 1]);
                for (int beta = 0; beta < first; ++beta) {
                    const int bit = partial[(beta + first - 1) * 2];
                    state[beta + first - 1] = (1 - 2 * bit) * llr[beta] + llr[beta + first];
                }
                top_layer = depth - 2;
            } else {
                first = static_cast<int>(lambda[layer]);
                second = static_cast<int>(lambda[layer + 1]);
                for (int beta = 0; beta < first; ++beta) {
                    const int bit = partial[(beta + first - 1) * 2];
                    state[beta + first - 1] = (1 - 2 * bit) * state[beta + second - 1] +
                                            state[beta + first + second - 1];
                }
                top_layer = layer - 1;
            }
            for (int i_layer = top_layer; i_layer >= 0; --i_layer) {
                first = static_cast<int>(lambda[i_layer]);
                second = static_cast<int>(lambda[i_layer + 1]);
                for (int beta = 0; beta < first; ++beta) {
                    state[beta + first - 1] = f_min_sum(state[beta + second - 1],
                                                        state[beta + first + second - 1]);
                }
            }
        }
    }

    void reset() {
        first_pruned = -1;
        std::fill(pm.begin(), pm.end(), 0.0);
        std::fill(p.begin(), p.end(), 0.0);
        std::fill(c.begin(), c.end(), 0);
        std::fill(u.begin(), u.end(), 0);
        std::fill(active.begin(), active.end(), 0);
        active[0] = 1;
    }

    void step(int phi, int expression_width, const std::int64_t *lambda,
              const std::int64_t *llr_layer, const std::int64_t *bit_layer,
              std::int8_t action, const std::int64_t *expression,
              const double *llr, int options) {
        // FER needs the final decision; intermediate all-zero-path diagnostics
        // do not participate in pruning or path metrics and are omitted.
        propagate(phi, lambda, llr_layer, llr, options);
        if (action == 0) {
            std::fill(candidates.begin(), candidates.end(), std::numeric_limits<double>::max());
            int active_count = 0;
            for (int path = 0; path < L; ++path) {
                before[path] = active[path];
                after[path] = active[path];
                if (active[path]) {
                    ++active_count;
                    const double value = p[static_cast<std::size_t>(path) * (N - 1)];
                    const bool hard = value < 0.0;
                    candidates[path] = pm[path] + std::abs(value) * (hard ? 1.0 : 0.0);
                    candidates[L + path] = pm[path] + std::abs(value) * (hard ? 0.0 : 1.0);
                }
            }
            const int middle = std::max(1, std::min(2 * active_count, L));
            std::copy(candidates.begin(), candidates.end(), ordered.begin());
            if (options & 1) {
                std::nth_element(ordered.begin(), ordered.begin() + middle - 1, ordered.end());
            } else {
                std::sort(ordered.begin(), ordered.end());
            }
            const double threshold = ordered[middle - 1];
            for (int candidate = 0; candidate < 2 * L; ++candidate) {
                // Preserve the reference's inclusive threshold and tie behavior.
                keep[candidate] = active_count && candidates[candidate] <= threshold;
            }
            // The unique all-zero prefix stays in slot 0 when its zero branch
            // survives. Track the actual keep decision, including legacy ties.
            if (first_pruned < 0 && !keep[0]) first_pruned = phi;
            int free_count = 0;
            for (int path = 0; path < L; ++path) {
                if (!keep[path] && !keep[L + path]) {
                    after[path] = 0;
                    available[free_count++] = path;
                }
            }
            std::fill(clones.begin(), clones.end(), -1);
            for (int path = 0; path < L; ++path) {
                if (before[path] && keep[path] && keep[L + path] && free_count) {
                    clones[path] = available[--free_count];
                }
            }
            for (int path = 0; path < L; ++path) active[path] = after[path];
            for (int path = 0; path < L; ++path) {
                if (after[path] && !keep[path] && keep[L + path]) {
                    pm[path] = candidates[L + path];
                    decision(phi, path) = 1;
                    c[static_cast<std::size_t>(path) * (N - 1) * 2 + phi % 2] = 1;
                    update_sums(phi, lambda, bit_layer, path);
                } else if (after[path] && keep[path] && !keep[L + path]) {
                    pm[path] = candidates[path];
                    decision(phi, path) = 0;
                    c[static_cast<std::size_t>(path) * (N - 1) * 2 + phi % 2] = 0;
                    update_sums(phi, lambda, bit_layer, path);
                }
                const int destination = clones[path];
                if (destination < 0) continue;
                std::copy_n(p.data() + static_cast<std::size_t>(path) * (N - 1), N - 1,
                            p.data() + static_cast<std::size_t>(destination) * (N - 1));
                // Future decisions are zero on every path. Do not copy them.
                const int history_end = options & 2 ? phi : N;
                std::copy_n(u.data() + static_cast<std::size_t>(path) * N, history_end,
                            u.data() + static_cast<std::size_t>(destination) * N);
                std::copy_n(c.data() + static_cast<std::size_t>(path) * (N - 1) * 2, (N - 1) * 2,
                            c.data() + static_cast<std::size_t>(destination) * (N - 1) * 2);
                active[destination] = 1;
                pm[path] = candidates[path];
                pm[destination] = candidates[L + path];
                decision(phi, path) = 0;
                decision(phi, destination) = 1;
                c[static_cast<std::size_t>(path) * (N - 1) * 2 + phi % 2] = 0;
                c[static_cast<std::size_t>(destination) * (N - 1) * 2 + phi % 2] = 1;
                update_sums(phi, lambda, bit_layer, path);
                update_sums(phi, lambda, bit_layer, destination);
            }
        } else {
            for (int path = 0; path < L; ++path) {
                if (!active[path]) continue;
                int target = 0;
                for (int slot = 0; slot < expression_width; ++slot) {
                    if (expression[slot] >= 0) {
                        target ^= decision(static_cast<int>(expression[slot]), path);
                    }
                }
                const double value = p[static_cast<std::size_t>(path) * (N - 1)];
                const int hard = value < 0.0 ? 1 : 0;
                pm[path] += std::abs(value) * (hard != target ? 1.0 : 0.0);
                decision(phi, path) = static_cast<std::int8_t>(target);
                c[static_cast<std::size_t>(path) * (N - 1) * 2 + phi % 2] = static_cast<std::int8_t>(target);
                update_sums(phi, lambda, bit_layer, path);
            }
        }
    }

    bool legal(int path, const std::int64_t *profile,
               const std::uint32_t *weights, int dimension) const {
        std::uint32_t syndrome=0;
        if(weights) for(int i=0;i<dimension;++i)
            if(decision(static_cast<int>(profile[i]),path)) syndrome^=weights[i];
        return syndrome==0;
    }

    double log_ratio(int path, const double *llr) {
        std::copy_n(u.data()+static_cast<std::size_t>(path)*N,N,word.data());
        for(int width=1;width<N;width*=2)
            for(int start=0;start<N;start+=2*width)
                for(int bit=0;bit<width;++bit) word[start+bit]^=word[start+width+bit];
        long double cost=0;
        for(int bit=0;bit<N;++bit) if(word[bit]) cost+=llr[bit];
        return -static_cast<double>(cost); // log P(y|candidate)/P(y|all-zero)
    }

    int choose(const std::int64_t *profile, const std::uint32_t *weights,
               int dimension, bool &crc_failed) const {
        int best=-1, fallback=-1;
        double metric=std::numeric_limits<double>::infinity(), fallback_metric=metric;
        for(int path=0;path<L;++path){
            if(!active[path])continue;
            if(pm[path]<fallback_metric){fallback_metric=pm[path];fallback=path;}
            std::uint32_t syndrome=0;
            if(weights)for(int i=0;i<dimension;++i)
                if(decision(static_cast<int>(profile[i]),path))syndrome^=weights[i];
            if(!syndrome&&pm[path]<metric){metric=pm[path];best=path;}
        }
        crc_failed=best<0;
        return best<0?fallback:best;
    }

};

struct FerArrayDeleter {
    void operator()(PyArrayObject *array) const { Py_XDECREF(array); }
};
using FerArray = std::unique_ptr<PyArrayObject, FerArrayDeleter>;
FerArray fer_array(PyObject *object, int dtype) {
    return FerArray(reinterpret_cast<PyArrayObject *>(PyArray_FROM_OTF(object, dtype, NPY_ARRAY_IN_ARRAY)));
}

PyObject *decode_stats(PyObject *, PyObject *args) {
    int N, L, payload, return_paths = 0, options = 7;
    PyObject *lambda_obj, *llr_layer_obj, *bit_layer_obj, *actions_obj, *expression_obj, *llr_obj;
    PyObject *profile_obj, *weights_obj, *terminal_obj=Py_None;
    if (!PyArg_ParseTuple(args, "iOOOOOOiOOi|piO", &N, &lambda_obj, &llr_layer_obj,
                         &bit_layer_obj, &actions_obj, &expression_obj, &llr_obj,
                         &L, &profile_obj, &weights_obj, &payload, &return_paths, &options, &terminal_obj)) return nullptr;
    if (N <= 1 || (N & (N - 1)) || L < 1 || L > 1024 || options < 0 || options > 7) {
        PyErr_SetString(PyExc_ValueError, "invalid N, L, or optimization options"); return nullptr;
    }
    auto lambda = fer_array(lambda_obj, NPY_INT64);
    auto llr_layer = fer_array(llr_layer_obj, NPY_INT64);
    auto bit_layer = fer_array(bit_layer_obj, NPY_INT64);
    auto actions = fer_array(actions_obj, NPY_INT8);
    auto expression = fer_array(expression_obj, NPY_INT64);
    auto llr = fer_array(llr_obj, NPY_DOUBLE);
    if (!lambda || !llr_layer || !bit_layer || !actions || !expression || !llr) return nullptr;
    int depth = 0; for (int value = N; value > 1; value >>= 1) ++depth;
    if (PyArray_NDIM(llr.get()) != 2 || PyArray_DIM(llr.get(), 1) != N ||
        !check_shape(lambda.get(), 1, {depth + 1}) ||
        !check_shape(llr_layer.get(), 1, {N}) || !check_shape(bit_layer.get(), 1, {N}) ||
        !check_shape(actions.get(), 1, {N}) || PyArray_NDIM(expression.get()) != 2 ||
        PyArray_DIM(expression.get(), 0) != N || PyArray_DIM(expression.get(), 1) < 1) {
        PyErr_SetString(PyExc_ValueError, "invalid FER decoder array shape"); return nullptr;
    }
    const npy_intp M = PyArray_DIM(llr.get(), 0);
    const npy_intp width = PyArray_DIM(expression.get(), 1);
    const auto *actions_data = static_cast<const std::int8_t *>(PyArray_DATA(actions.get()));
    const auto *expression_data = static_cast<const std::int64_t *>(PyArray_DATA(expression.get()));
    for (int phi = 0; phi < N; ++phi) {
        if (actions_data[phi] < 0 || actions_data[phi] > 5) {
            PyErr_SetString(PyExc_ValueError, "invalid decoder action"); return nullptr;
        }
        for (npy_intp slot = 0; slot < width; ++slot) {
            const auto bit = expression_data[phi * width + slot];
            if (bit < -1 || bit >= phi) {
                PyErr_SetString(PyExc_ValueError, "frozen expressions must be causal"); return nullptr;
            }
        }
    }
    const auto *llr_data = static_cast<const double *>(PyArray_DATA(llr.get()));
    for (npy_intp i = 0; i < M * N; ++i) {
        if (!std::isfinite(llr_data[i])) {
            PyErr_SetString(PyExc_ValueError, "LLRs must be finite"); return nullptr;
        }
    }
    FerArray profile, weights;
    const std::int64_t *profile_data = nullptr;
    const std::uint32_t *weights_data = nullptr;
    int dimension = 0;
    if (profile_obj != Py_None || weights_obj != Py_None) {
        if (profile_obj == Py_None || weights_obj == Py_None) {
            PyErr_SetString(PyExc_ValueError, "CRC needs both profile and weights"); return nullptr;
        }
        profile = fer_array(profile_obj, NPY_INT64);
        weights = fer_array(weights_obj, NPY_UINT32);
        if (!profile || !weights) return nullptr;
        if (PyArray_NDIM(profile.get()) != 1 || PyArray_NDIM(weights.get()) != 1 ||
            PyArray_DIM(profile.get(), 0) != PyArray_DIM(weights.get(), 0) ||
            payload < 1 || payload > PyArray_DIM(profile.get(), 0)) {
            PyErr_SetString(PyExc_ValueError, "invalid CRC metadata"); return nullptr;
        }
        dimension = static_cast<int>(PyArray_DIM(profile.get(), 0));
        profile_data = static_cast<const std::int64_t *>(PyArray_DATA(profile.get()));
        weights_data = static_cast<const std::uint32_t *>(PyArray_DATA(weights.get()));
        for (int i = 0; i < dimension; ++i) {
            if (profile_data[i] < 0 || profile_data[i] >= N ||
                (i && profile_data[i] <= profile_data[i - 1]) || actions_data[profile_data[i]] != 0) {
                PyErr_SetString(PyExc_ValueError, "CRC profile must contain sorted information positions"); return nullptr;
            }
        }
    }
    if(return_paths||terminal_obj==Py_None){PyErr_SetString(PyExc_ValueError,"stats needs message mapping");return nullptr;}
    auto terminal=fer_array(terminal_obj,NPY_INT64);
    if(!terminal||PyArray_NDIM(terminal.get())!=2||PyArray_DIM(terminal.get(),0)<payload||payload<1||PyArray_DIM(terminal.get(),1)<1){
        PyErr_SetString(PyExc_ValueError,"invalid message mapping");return nullptr;
    }
    auto *terminal_data=static_cast<const std::int64_t *>(PyArray_DATA(terminal.get()));
    const npy_intp terminal_width=PyArray_DIM(terminal.get(),1);
    for(npy_intp i=0;i<PyArray_SIZE(terminal.get());++i)if(terminal_data[i]<-1||terminal_data[i]>=N){
        PyErr_SetString(PyExc_ValueError,"message index out of range");return nullptr;
    }
    npy_intp error_dims[] = {M}, path_dims[] = {M, L, N}, list_dims[] = {M, L};
    FerArray errors(reinterpret_cast<PyArrayObject *>(PyArray_SimpleNew(1, error_dims, NPY_BOOL)));
    npy_intp diag_dims[] = {M,4};
    FerArray diagnostics(reinterpret_cast<PyArrayObject *>(PyArray_SimpleNew(2,diag_dims,NPY_INT32)));
    FerArray likelihoods(reinterpret_cast<PyArrayObject *>(PyArray_SimpleNew(2,diag_dims,NPY_DOUBLE)));
    if(!diagnostics||!likelihoods)return nullptr;
    auto *diag=static_cast<std::int32_t *>(PyArray_DATA(diagnostics.get()));
    auto *scores=static_cast<double *>(PyArray_DATA(likelihoods.get()));
    FerArray paths, metrics, active;
    FerArray bit_errors(reinterpret_cast<PyArrayObject *>(PyArray_SimpleNew(1,error_dims,NPY_UINT32)));
    if(!bit_errors)return nullptr;
    auto *bit_errors_data=static_cast<std::uint32_t *>(PyArray_DATA(bit_errors.get()));
    if (!errors) return nullptr;
    if (return_paths) {
        paths.reset(reinterpret_cast<PyArrayObject *>(PyArray_ZEROS(3, path_dims, NPY_BYTE, 0)));
        metrics.reset(reinterpret_cast<PyArrayObject *>(PyArray_ZEROS(2, list_dims, NPY_DOUBLE, 0)));
        active.reset(reinterpret_cast<PyArrayObject *>(PyArray_ZEROS(2, list_dims, NPY_BOOL, 0)));
        if (!paths || !metrics || !active) return nullptr;
    }
    auto *errors_data = static_cast<npy_bool *>(PyArray_DATA(errors.get()));
    auto *paths_data = return_paths ? static_cast<std::int8_t *>(PyArray_DATA(paths.get())) : nullptr;
    auto *metrics_data = return_paths ? static_cast<double *>(PyArray_DATA(metrics.get())) : nullptr;
    auto *active_data = return_paths ? static_cast<npy_bool *>(PyArray_DATA(active.get())) : nullptr;
    const auto *lambda_data = static_cast<const std::int64_t *>(PyArray_DATA(lambda.get()));
    const auto *llr_layer_data = static_cast<const std::int64_t *>(PyArray_DATA(llr_layer.get()));
    const auto *bit_layer_data = static_cast<const std::int64_t *>(PyArray_DATA(bit_layer.get()));
    bool invalid_selection=false;
    try {
        FerWorkspace workspace(N, L);
        Py_BEGIN_ALLOW_THREADS
        for (npy_intp row = 0; row < M; ++row) {
            workspace.reset();
            for (int phi = 0; phi < N; ++phi) {
                workspace.step(phi, static_cast<int>(width), lambda_data, llr_layer_data,
                               bit_layer_data, actions_data[phi], expression_data + phi * width,
                               llr_data + row * N, options);
            }
            bool crc_failed=false;
            int selected=workspace.choose(profile_data,weights_data,dimension,crc_failed);
            if(selected<0){invalid_selection=true;break;}
            std::uint32_t count=0;
            for(int bit=0;bit<payload;++bit){
                unsigned char value=0;
                for(npy_intp i=0;i<terminal_width;++i){
                    auto position=terminal_data[bit*terminal_width+i];
                    if(position>=0&&selected>=0)value^=workspace.decision(static_cast<int>(position),selected);
                }
                count+=value;
            }
            bit_errors_data[row]=count;
            errors_data[row]=crc_failed||count>0;
            auto *d=diag+row*4; auto *s=scores+row*4;
            d[0]=0; d[1]=-1; d[2]=0; d[3]=0;
            std::fill_n(s,4,std::numeric_limits<double>::quiet_NaN());
            if(errors_data[row]) {
                d[0]=workspace.first_pruned>=0?1:2;
                d[1]=workspace.first_pruned;
                d[2]=crc_failed?16:0;
                s[0]=workspace.pm[selected];
                if(workspace.first_pruned<0) {
                    s[1]=workspace.pm[0];
                    if(workspace.pm[selected]==workspace.pm[0]) d[2]|=8;
                }
                const double *observation=llr_data+row*N;
                double scale=0;
                for(int bit=0;bit<N;++bit) scale+=std::abs(observation[bit]);
                const double tolerance=32*std::numeric_limits<double>::epsilon()*std::max(1.0,scale);
                double best=-std::numeric_limits<double>::infinity();
                s[2]=workspace.log_ratio(selected,observation);
                for(int path=0;path<L;++path) {
                    if(!workspace.active[path]||!workspace.legal(path,profile_data,weights_data,dimension))continue;
                    ++d[3];
                    const double score=path==selected?s[2]:workspace.log_ratio(path,observation);
                    best=std::max(best,score);
                }
                if(d[3]) {
                    s[3]=best;
                    if(best>tolerance)d[2]|=1;
                    if(best>s[2]+tolerance)d[2]|=2;
                    if(!crc_failed&&s[2]>tolerance)d[2]|=4;
                }
            }
            if (return_paths) {
                for (int path = 0; path < L; ++path) {
                    active_data[row * L + path] = workspace.active[path];
                    if (!workspace.active[path]) continue;
                    metrics_data[row * L + path] = workspace.pm[path];
                    std::copy_n(workspace.u.data() + static_cast<std::size_t>(path) * N, N,
                                paths_data + (row * L + path) * N);
                }
            }
        }
        Py_END_ALLOW_THREADS
        if(invalid_selection){PyErr_SetString(PyExc_ValueError,"SCL path metrics overflowed; scale the LLR inputs");return nullptr;}
    } catch (const std::bad_alloc &) {
        return PyErr_NoMemory();
    }
    if (return_paths) return Py_BuildValue("NNNN", errors.release(), paths.release(), metrics.release(), active.release());
    return Py_BuildValue("NNNN",errors.release(),bit_errors.release(),diagnostics.release(),likelihoods.release());
}

PyMethodDef fer_methods[] = {
    {"decode_stats", reinterpret_cast<PyCFunction>(decode_stats), METH_VARARGS,
     "FER/BER plus all-zero pruning, terminal competition and final-list exact likelihood diagnostics."},
    {nullptr, nullptr, 0, nullptr}
};
PyModuleDef fer_module = {
    PyModuleDef_HEAD_INIT, "_scl_diagnostics_cpp", "All-zero SCL error diagnostics with exact final-list channel likelihood comparison.",
    -1, fer_methods, nullptr, nullptr, nullptr, nullptr
};
}

PyMODINIT_FUNC PyInit__scl_diagnostics_cpp(void) {
    import_array();
    return PyModule_Create(&fer_module);
}

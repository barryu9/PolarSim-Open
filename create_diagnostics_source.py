"""Instrument a separate SCL DLL without changing any legacy sampling kernel."""
from pathlib import Path

root=Path(__file__).resolve().parent
source=(root/'polar_sim/native/scl_metrics_cpp.cpp').read_text(encoding='utf-8')
source=source.replace('_scl_metrics_cpp','_scl_diagnostics_cpp')
source=source.replace('// Separate FER-only backend. Keep the production DLL and its protocol hash intact.',
    '// Independent all-zero SCL diagnostics. Legacy sampling DLLs remain immutable.')
source=source.replace('Independent FER-only SCL optimization prototype.', 'All-zero SCL error diagnostics with exact final-list channel likelihood comparison.')
source=source.replace('    int N, L, depth;', '    int N, L, depth, first_pruned = -1;\n    std::vector<std::int8_t> word;')
source=source.replace('        depth = 0;', '        word.resize(N);\n        depth = 0;',1)
source=source.replace('    void reset() {','    void reset() {\n        first_pruned = -1;')
source=source.replace('            int free_count = 0;', '''            // The unique all-zero prefix stays in slot 0 when its zero branch
            // survives. Track the actual keep decision, including legacy ties.
            if (first_pruned < 0 && !keep[0]) first_pruned = phi;
            int free_count = 0;''')
anchor='    int choose(const std::int64_t *profile'
source=source.replace(anchor,'''    bool legal(int path, const std::int64_t *profile,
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

'''+anchor)
source=source.replace('    FerArray paths, metrics, active;', '''    npy_intp diag_dims[] = {M,4};
    FerArray diagnostics(reinterpret_cast<PyArrayObject *>(PyArray_SimpleNew(2,diag_dims,NPY_INT32)));
    FerArray likelihoods(reinterpret_cast<PyArrayObject *>(PyArray_SimpleNew(2,diag_dims,NPY_DOUBLE)));
    if(!diagnostics||!likelihoods)return nullptr;
    auto *diag=static_cast<std::int32_t *>(PyArray_DATA(diagnostics.get()));
    auto *scores=static_cast<double *>(PyArray_DATA(likelihoods.get()));
    FerArray paths, metrics, active;''')
source=source.replace('            if (return_paths) {\n                for (int path', '''            auto *d=diag+row*4; auto *s=scores+row*4;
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
                for (int path''')
source=source.replace('return Py_BuildValue("NN",errors.release(),bit_errors.release());',
    'return Py_BuildValue("NNNN",errors.release(),bit_errors.release(),diagnostics.release(),likelihoods.release());')
source=source.replace('    try {\n        FerWorkspace workspace', '    bool invalid_selection=false;\n    try {\n        FerWorkspace workspace')
source=source.replace('            std::uint32_t count=0;', '            if(selected<0){invalid_selection=true;break;}\n            std::uint32_t count=0;')
source=source.replace('        Py_END_ALLOW_THREADS\n    } catch', '        Py_END_ALLOW_THREADS\n        if(invalid_selection){PyErr_SetString(PyExc_ValueError,"SCL path metrics overflowed; scale the LLR inputs");return nullptr;}\n    } catch')
source=source.replace('Batch FER-only SCL with reference arithmetic, terminal CRC, and optional debug lists.',
    'FER/BER plus all-zero pruning, terminal competition and final-list exact likelihood diagnostics.')
(root/'polar_sim/native/scl_diagnostics_cpp.cpp').write_text(source,encoding='utf-8')


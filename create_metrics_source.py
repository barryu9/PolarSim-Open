"""Derive a new independent BER kernel from the unchanged legacy decoder arithmetic."""
from pathlib import Path
root=Path(__file__).resolve().parent
text=(root/'polar_sim/native/scl_extended_cpp.cpp').read_text(encoding='utf-8')
start=text.index('    bool failed(');end=text.index('\n};',start)
text=text[:start]+'''    int choose(const std::int64_t *profile, const std::uint32_t *weights,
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
''' +text[end:]
text=text.replace('decode_fer','decode_stats').replace('_scl_extended_cpp','_scl_metrics_cpp')
text=text.replace('PyObject *profile_obj, *weights_obj;','PyObject *profile_obj, *weights_obj, *terminal_obj=Py_None;')
text=text.replace('"iOOOOOOiOOi|pi"','"iOOOOOOiOOi|piO"').replace('&return_paths, &options))','&return_paths, &options, &terminal_obj))')
marker='    npy_intp error_dims[]'
index=text.index(marker)
text=text[:index]+'''    if(return_paths||terminal_obj==Py_None){PyErr_SetString(PyExc_ValueError,"stats needs message mapping");return nullptr;}
    auto terminal=fer_array(terminal_obj,NPY_INT64);
    if(!terminal||PyArray_NDIM(terminal.get())!=2||PyArray_DIM(terminal.get(),0)<payload||payload<1||PyArray_DIM(terminal.get(),1)<1){
        PyErr_SetString(PyExc_ValueError,"invalid message mapping");return nullptr;
    }
    auto *terminal_data=static_cast<const std::int64_t *>(PyArray_DATA(terminal.get()));
    const npy_intp terminal_width=PyArray_DIM(terminal.get(),1);
    for(npy_intp i=0;i<PyArray_SIZE(terminal.get());++i)if(terminal_data[i]<-1||terminal_data[i]>=N){
        PyErr_SetString(PyExc_ValueError,"message index out of range");return nullptr;
    }
''' +text[index:]
text=text.replace('    FerArray paths, metrics, active;','    FerArray paths, metrics, active;\n    FerArray bit_errors(reinterpret_cast<PyArrayObject *>(PyArray_SimpleNew(1,error_dims,NPY_UINT32)));\n    if(!bit_errors)return nullptr;\n    auto *bit_errors_data=static_cast<std::uint32_t *>(PyArray_DATA(bit_errors.get()));')
text=text.replace('            errors_data[row] = workspace.failed(profile_data, weights_data, dimension, payload);','''            bool crc_failed=false;
            int selected=workspace.choose(profile_data,weights_data,dimension,crc_failed);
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
            errors_data[row]=crc_failed||count>0;''')
text=text.replace('    return reinterpret_cast<PyObject *>(errors.release());','    return Py_BuildValue("NN",errors.release(),bit_errors.release());')
(root/'polar_sim/native/scl_metrics_cpp.cpp').write_text(text,encoding='utf-8')
print('Independent metrics source generated; legacy source/DLLs unchanged')

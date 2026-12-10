###############################
# Read timing constraints
###############################

set sc_default_mode "**sc_default_mode**"

# Record every SDC read so sc_report_scenarios can list them
set sc_sdc_files_read []

if { [sc_cfg_tool_task_get var load_sdcs] } {
    if { [sc_has_sta_mcmm_support] } {
        if { ![sc_cfg_exists constraint timing mode] } {
            set sc_modes [list $sc_default_mode]
        } else {
            foreach scenario $sc_scenarios {
                set mode [sc_cfg_get constraint timing scenario $scenario mode]
                if { $mode == {} } {
                    set mode $sc_default_mode
                }
                lappend sc_modes $mode
            }
        }
        set base_sdcs []
        foreach fs [sc_get_filesets] {
            lassign $fs fs_lib fs_name
            lappend base_sdcs {*}[sc_cfg_get_fileset $fs_lib $fs_name sdc]
        }
        set sc_modes [lsort -unique $sc_modes]
        foreach mode $sc_modes {
            puts "Creating mode: $mode"

            set mode_sdcs []
            if { [file exists "inputs/${sc_topmodule}.${mode}.sdc"] } {
                lappend mode_sdcs "inputs/${sc_topmodule}.${mode}.sdc"
            } elseif { $mode == $sc_default_mode } {
                if { [file exists "inputs/${sc_topmodule}.sdc"] } {
                    lappend mode_sdcs "inputs/${sc_topmodule}.sdc"
                } else {
                    lappend mode_sdcs {*}$base_sdcs
                }
            } else {
                lappend mode_sdcs {*}$base_sdcs
                foreach sdcinfo [sc_cfg_get constraint timing mode $mode sdcfileset] {
                    lassign $sdcinfo lib mode_fileset
                    foreach fs [sc_get_filesets -library $lib -filesets $mode_fileset] {
                        lassign $fs fs_lib fs_name
                        lappend mode_sdcs {*}[sc_cfg_get_fileset $fs_lib $fs_name sdc]
                    }
                }
            }

            foreach sdc $mode_sdcs {
                puts "Reading SDC into mode ($mode): ${sdc}"
                read_sdc -mode $mode $sdc
                lappend sc_sdc_files_read "($mode) $sdc"
            }

            if { [llength $mode_sdcs] == 0 } {
                # Read an empty SDC to ensure the mode is created
                set fid [open "sc_empty.sdc" "w"]
                close $fid
                read_sdc -mode $mode sc_empty.sdc
            }
        }
    } else {
        if { [file exists "inputs/${sc_topmodule}.sdc"] } {
            set sdc "inputs/${sc_topmodule}.sdc"
            puts "Reading SDC: ${sdc}"
            read_sdc $sdc
            lappend sc_sdc_files_read $sdc
        } else {
            set sdcs []
            foreach fs [sc_get_filesets] {
                lassign $fs fs_lib fs_name
                lappend sdcs {*}[sc_cfg_get_fileset $fs_lib $fs_name sdc]
            }
            if { [llength $sdcs] > 0 } {
                foreach sdc $sdcs {
                    puts "Reading SDC: ${sdc}"
                    read_sdc $sdc
                    lappend sc_sdc_files_read $sdc
                }
            } else {
                # fall back on default auto generated constraints file
                set sdc [sc_cfg_tool_task_get var opensta_generic_sdc]
                puts "Reading SDC: ${sdc}"
                utl::warn FLW 1 "Defaulting back to default SDC"
                read_sdc "${sdc}"
                lappend sc_sdc_files_read "(generic fallback) $sdc"
            }
        }
    }
}

if { [sc_has_sta_mcmm_support] } {
    foreach scene $sc_scenarios {
        set libs [lsort -unique [dict get $sc_liberty_map $scene]]

        utl::info FLW 10 "Creating scene: $scene"
        # Without SDCs no mode was created, so the scene takes the current one
        set mode_args []
        if { [sc_cfg_tool_task_get var load_sdcs] } {
            set mode [sc_cfg_get constraint timing scenario $scene mode]
            if { $mode == {} } {
                set mode $sc_default_mode
            }
            utl::info FLW 11 "  with mode: $mode"
            set mode_args [list -mode $mode]
        }
        utl::info FLW 11 "  with liberty files ([llength $libs]):"
        foreach lib $libs {
            utl::info FLW 11 "    $lib"
        }
        define_scene $scene {*}$mode_args -liberty $libs
    }
}

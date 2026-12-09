# latexmkrc
$max_repeat = 8;
# Set the TEXMFCACHE environment variable to an absolute path
$ENV{'TEXMFCACHE'} = "./cache";
add_cus_dep('glo', 'gls', 0, 'run_makeglossaries');
add_cus_dep('acn', 'acr', 0, 'run_makeglossaries');

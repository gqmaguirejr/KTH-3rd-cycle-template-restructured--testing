# latexmkrc
# Set the TEXMFCACHE environment variable to an absolute path
$ENV{'TEXMFCACHE'} = "./cache";
add_cus_dep('glo', 'gls', 0, 'run_makeglossaries');
add_cus_dep('acn', 'acr', 0, 'run_makeglossaries');

sub run_makeglossaries {
  my ($base, $path) = fileparse($_[0]);
  my $dir = ($path && $path ne './') ? "-d \"$path\"" : '';
  return system("makeglossaries $dir \"$base\"");
}
